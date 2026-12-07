"""Revisión local en segundo plano de hasta 20 resultados del Radar."""
import json
import threading
import uuid
from datetime import datetime, timezone

from . import completar, db, oportunidades

KEY = "radar_lote_revision"
MAX = 20
LOCK = threading.RLock()
HILO = None
PENDIENTES = {"pendiente", "revisando"}
MOTIVOS = {
    "pendiente": "Pendiente de revisar.",
    "revisando": "Consultando la web propia.",
    "revisada": "Web consultada. Se actualizó el semáforo.",
    "ya_revisada": "Ya había una comprobación reciente.",
    "sin_web": "No hay un enlace de web propia que comprobar.",
    "fuente_externa": "Solo hay un enlace a una plataforma o red social. Revisión manual.",
    "referencia_no_admitida": "Esta fuente no admite revisión automática por ficha.",
    "no_comprobada": "No se pudo leer o comprobar la web. No se da por ausente.",
    "candidatas": "Se encontraron enlaces candidatos. Confirma la sucursal antes de utilizarlos.",
    "sin_candidatas": "No se encontró un candidato. La web sigue sin comprobar.",
    "busqueda_pendiente": "No se pudo comprobar con las fuentes disponibles. Puedes buscar a mano.",
    "evidencia_guardada": "La ficha ya tiene evidencia de una revisión.",
}


def _ahora():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _leer():
    return json.loads(db.get_setting(KEY, "{}") or "{}")


def _guardar(job):
    db.set_setting(KEY, json.dumps(job, ensure_ascii=False))
    return job


def _normalizar(job):
    if job.get("estado") in ("en_curso", "pausando") and not (HILO and HILO.is_alive()):
        job["estado"] = "pausado"
        for item in job["items"]:
            if item["estado"] == "revisando":
                item["estado"] = "pendiente"
        _guardar(job)
    return job


def _snapshot(job):
    if not job:
        return {}
    counts = {s: 0 for s in MOTIVOS}
    items = []
    for row in job["items"]:
        s = row["estado"]
        counts[s] += 1
        items.append({**row, "motivo": MOTIVOS[s]})
    return {**job, "items": items, "total": len(items),
            "procesados": len(items) - sum(counts[s] for s in PENDIENTES), "conteo": counts}


def estado():
    with LOCK:
        return _snapshot(_normalizar(_leer()))


def _lanzar(job):
    global HILO
    job["estado"] = "en_curso"
    _guardar(job)
    HILO = threading.Thread(target=_worker, args=(job["id"],), name="radar-revision", daemon=True)
    HILO.start()
    return _snapshot(job)


def iniciar(items, buscar_pendientes=False):
    if not isinstance(items, list) or not 1 <= len(items) <= MAX:
        raise ValueError("Selecciona entre 1 y 20 negocios.")
    out, seen = [], set()
    for it in items:
        if not isinstance(it, dict):
            raise ValueError("Uno de los resultados no es válido.")
        ref = str(it.get("ref") or "").strip()[:100]
        if not ref or ref in seen:
            continue
        seen.add(ref)
        url = completar.url_publica(it.get("url"))
        if it.get("ya_comprobada") is True:
            status = "evidencia_guardada"
        elif not oportunidades.REF.fullmatch(ref):
            status = "referencia_no_admitida"
        elif not url:
            status = "sin_web"
        elif completar._externa(url):
            status = "fuente_externa"
        else:
            status = "pendiente"
        modo = "buscar" if buscar_pendientes and status in ("sin_web", "fuente_externa") else "leer"
        if modo == "buscar":
            status = "pendiente"
        out.append({"ref": ref, "nombre": str(it.get("nombre") or "Negocio")[:180], "direccion": str(it.get("direccion") or "")[:220],
                    "url": url, "estado": status, "modo": modo})
    if not out:
        raise ValueError("No hay negocios seleccionados.")
    with LOCK:
        job = _normalizar(_leer())
        if job.get("estado") in ("en_curso", "pausando", "pausado"):
            raise ValueError("Ya hay un lote abierto. Reanúdalo o ciérralo antes de iniciar otro.")
        return _lanzar({"id": uuid.uuid4().hex, "creado": _ahora(), "items": out})


def mandar(accion):
    with LOCK:
        job = _normalizar(_leer())
        if accion == "pausar" and job.get("estado") == "en_curso":
            job["estado"] = "pausando"
            return _snapshot(_guardar(job))
        if accion == "reanudar" and job.get("estado") == "pausado":
            return _lanzar(job)
        if accion == "cerrar" and job.get("estado") in ("pausado","terminado"):
            job["estado"] = "cerrado"
            return _snapshot(_guardar(job))
        raise ValueError("Esa acción no está disponible en el estado actual.")


def _worker(jid):
    while True:
        with LOCK:
            job = _leer()
            if job.get("id") != jid or job.get("estado") not in ("en_curso", "pausando"):
                return
            pendientes = [it for it in job["items"] if it["estado"] == "pendiente"]
            if not pendientes or job["estado"] == "pausando":
                job["estado"] = "pausado" if pendientes else "terminado"
                _guardar(job)
                return
            item = pendientes[0]
            item["estado"] = "revisando"
            _guardar(job)
        candidatos = None
        try:
            if item.get("modo") == "buscar":
                from . import web_candidatas
                candidatos = web_candidatas.buscar(item["nombre"], item.get("direccion"))
                status = {"candidatas": "candidatas", "sin_resultados": "sin_candidatas"}.get(candidatos.get("estado"), "busqueda_pendiente")
            else:
                result = oportunidades.revisar([{"ref": item["ref"], "url": item["url"]}])
                status = result[0]["estado"] if result else "no_comprobada"
        except Exception:
            status = "busqueda_pendiente" if item.get("modo") == "buscar" else "no_comprobada"
        if status not in MOTIVOS or status in PENDIENTES:
            status = "no_comprobada"
        with LOCK:
            job = _leer()
            if job.get("id") != jid:
                return
            for fila in job["items"]:
                if fila["ref"] == item["ref"]:
                    fila["estado"] = status
                    if candidatos is not None:
                        fila["busqueda_web"] = candidatos
                    break
            _guardar(job)
