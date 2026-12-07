"""Prioridad comercial explicable. Una ficha incompleta nunca es prueba de una carencia."""
import json
import re
from collections import defaultdict

from . import completar, db

REF = re.compile(r"(?:overture/[a-zA-Z0-9-]{1,80}|(?:node|way|relation)/[0-9]{1,20})\Z")
NIVELES = {"alta": "Alta", "media": "Media", "baja": "Baja", "pendiente": "Sin revisar"}


def _dict(data):
    try:
        v = json.loads(data)
        return v if isinstance(v, dict) else {}
    except (TypeError, ValueError):
        return {}


def clasificar(item, manual=None, auto=None, negocio=None, ajuste=None):
    manual, auto, negocio = manual or {}, auto or {}, negocio or {}
    estado_web = manual.get("estado_web") or ("localizada" if manual.get("web") else "sin_revisar")
    estado_reserva = manual.get("estado_reserva") or "sin_revisar"
    fuente = manual.get("fuente") or ""
    fecha = manual.get("fecha") or ""
    motivos, detalles = [], []
    if estado_web == "sin_revisar" and negocio.get("web_status") == "no_encontrada" and not negocio.get("web_url"):
        estado_web = "no_localizada"
        if not fuente:
            detalles.append("Estado de web marcado en el CRM.")
    web = completar.url_publica((manual.get("web") or negocio.get("web_url") or item.get("web_url")))
    candidata = bool(web and not completar._externa(web))
    if estado_web == "sin_revisar" and auto.get("estado_web") == "localizada":
        estado_web = "localizada"
    if estado_reserva == "sin_revisar":
        estado_reserva = auto.get("estado_reserva", "sin_revisar")
    if auto.get("fuente") and auto.get("fuente") != fuente:
        detalles.append("Hay una comprobación adicional de la web pública.")
    if not fuente:
        fuente, fecha = auto.get("fuente", ""), auto.get("fecha", "")
    if estado_web == "no_localizada":
        motivos.append("Web propia no localizada en la revisión.")
    if estado_reserva == "solo_telefono":
        motivos.append("La ficha revisada solo ofrece citas por teléfono.")
    if estado_reserva == "no_localizada" and not motivos:
        motivos.append("No se vio un enlace de reserva en la página revisada.")
    elif estado_reserva == "no_localizada":
        detalles.append("No se vio un enlace de reserva; puede existir en otra página.")
    if estado_web == "localizada":
        detalles.append("Web propia localizada.")
    elif estado_web == "sin_revisar":
        detalles.append("Web listada, aún no comprobada." if candidata else "Web propia sin revisar.")
    if estado_reserva in ("online", "enlace_visible"):
        detalles.append("Reserva online comprobada." if estado_reserva == "online" else "Enlace de reservas localizado; no se hizo una reserva.")
    elif estado_reserva == "sin_revisar":
        detalles.append("Reservas sin revisar.")
    if len(motivos) >= 2:
        nivel = "alta"
    elif motivos:
        nivel = "media"
    elif estado_web == "localizada" and estado_reserva in ("online", "enlace_visible"):
        nivel = "baja"
    else:
        nivel = "pendiente"
    from . import recomendaciones
    r = {"nivel": nivel, "etiqueta": NIVELES[nivel], "motivos": motivos, "detalles": detalles,
         "fuente": fuente, "fecha": fecha, "puede_revisar": bool(candidata and REF.fullmatch(str(item.get("osm_ref") or "")) and (estado_web == "sin_revisar" or estado_reserva == "sin_revisar") and not auto)}
    enlace = completar.url_publica(manual.get("reserva")) if manual.get("estado_reserva") == estado_reserva else ""
    r["recomendacion"] = recomendaciones.sugerir({"estado_web": estado_web, "estado_reserva": estado_reserva, "url_reserva": enlace}, ajuste)
    return r


def _buscar_muchos(tabla, campo, ids, columnas, filtro=""):
    filas = []
    for inicio in range(0, len(ids), 300):
        lote = ids[inicio:inicio + 300]
        filas.extend(db.q("SELECT %s FROM %s WHERE %s IN (%s)%s" %
                          (columnas, tabla, campo, ",".join("?" for _ in lote), filtro), lote))
    return filas


def aplicar(items):
    refs = list({it["osm_ref"] for it in items if REF.fullmatch(str(it.get("osm_ref") or ""))})
    ids = list({it["guardado"] for it in items if it.get("guardado")})
    manuales = {r["business_id"]: _dict(r["data"]) for r in _buscar_muchos("ficha_publica", "business_id", ids, "business_id,data")}
    ajustes = {r["business_id"]: r for r in _buscar_muchos("recomendacion_manual", "business_id", ids, "business_id,texto")}
    negocios = {r["id"]: r for r in _buscar_muchos("businesses", "id", ids, "id,web_url,web_status")}
    auto = {r["ref"]: (r["url"], _dict(r["data"])) for r in _buscar_muchos(
        "radar_revision_web", "ref", refs, "ref,url,data", " AND revisada >= date('now','-30 days')")}
    for it in items:
        bid = it.get("guardado")
        url, data = auto.get(it.get("osm_ref"), ("", {}))
        # La revisión pertenece al mismo identificador y a la misma web. No se hereda de otra sucursal.
        if url != completar.url_publica(it.get("web_url")):
            data = {}
        it["oportunidad"] = clasificar(it, manuales.get(bid), data, negocios.get(bid), ajustes.get(bid))
    return items


def revisar(items):
    if not isinstance(items, list) or not 1 <= len(items) <= 5:
        raise ValueError("Selecciona de una a cinco fichas.")
    out, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            continue
        ref = str(item.get("ref") or "")
        url = completar.url_publica(item.get("url"))
        if not REF.fullmatch(ref) or ref in seen or not url or completar._externa(url):
            continue
        seen.add(ref)
        rows = db.q("SELECT data FROM radar_revision_web WHERE ref=? AND url=? AND revisada >= date('now','-30 days')", (ref, url))
        if rows:
            out.append({"ref": ref, "estado": "ya_revisada"})
            continue
        v = completar.revisar(url)
        if v.get("error"):
            out.append({"ref": ref, "estado": "no_comprobada"})
            continue
        d = {k: v.get(k, "") for k in ("estado_web", "estado_reserva", "fuente", "fecha")}
        db.ex("INSERT OR REPLACE INTO radar_revision_web(ref,url,data,revisada) VALUES(?,?,?,date('now'))",
              (ref, url, json.dumps(d, ensure_ascii=False)))
        out.append({"ref": ref, "estado": "revisada"})
    return out
