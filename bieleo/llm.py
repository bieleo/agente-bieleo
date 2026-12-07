"""IA para los agentes. Tú añades las IAs que quieras (registro de conexiones) y asignas una a cada agente.
Tipos de conexión: Ollama (local, gratis, privado) o servicio compatible con OpenAI (Groq, OpenRouter, Gemini, Mistral, LM Studio...).
Toda salida de IA se valida; si no cumple las reglas el agente usa su plantilla. La ejecución de agentes es solo local."""
import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit

from . import db, secretos


class LLMError(Exception):
    pass


PROVEEDORES = ("none", "ollama", "openai")
OLLAMA = "http://127.0.0.1:11434"
M = "qwen3:8b"
AGENTES_IA = {  # agente -> (modelo sugerido, para qué sirve la IA en ese agente)
    "coordinador": (M, "Entender órdenes escritas con tus palabras y elegir qué agente las hace."),
    "buscador": (M, "Charla sobre búsquedas y fuentes."), "crm": (M, "Charla sobre fichas y duplicados."),
    "plataforma": (M, "Charla sobre conexiones."), "calidad": (M, "Charla sobre las comprobaciones."), "interfaz": (M, "Charla sobre la interfaz."),
    "legal": (M, "Explicar con palabras sencillas los avisos legales (las comprobaciones son reglas fijas)."),
    "comercial": (M, "Párrafo personalizado de la propuesta."), "contratos": (M, "Explicar las cláusulas (el contrato es plantilla fija)."),
    "publicidad": (M, "Variantes de titulares y subtítulos de carteles."), "analista": (M, "Explicar el resumen."),
    "webs": (M, "Titular, subtítulo y «sobre nosotros» de la web."), "video": (M, "Charla sobre el guion (las escenas se generan con plantillas)."),
    "imagenes": (M, "Charla sobre fotos e ilustraciones."), "automatizaciones": (M, "Respuestas libres del asistente (solo con datos del negocio)."),
}


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _url_local(base):
    try:
        u = urlsplit(base or "")
        if (u.scheme not in ("http", "https") or u.hostname not in ("127.0.0.1", "localhost", "::1") or
            u.username is not None or u.password is not None or u.query or u.fragment):
            return ""
        host = "[::1]" if u.hostname == "::1" else "127.0.0.1"
        return urlunsplit((u.scheme, host + (":" + str(u.port) if u.port is not None else ""), u.path, "", ""))
    except (ValueError, TypeError):
        return ""


def _abrir_local(req, timeout):
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _SinRedireccion()).open(req, timeout=timeout)


def http(url, body, headers=None, timeout=120):
    destino = _url_local(url)
    if not destino:
        raise LLMError("Las solicitudes de agentes solo se envían a la IA local.")
    req = urllib.request.Request(destino, data=json.dumps(body).encode() if body is not None else None,
                                 headers=dict({"Content-Type": "application/json"}, **(headers or {})))
    try:
        with _abrir_local(req, timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise LLMError("El servicio de IA respondió con error %s." % e.code)
    except Exception as e:
        raise LLMError("No se pudo contactar con la IA (%s)." % type(e).__name__)


def es_local(base):
    return bool(_url_local(base))


def _modelo_nube(model):
    # Ollama anuncia modelos con :cloud o sufijos como :120b-cloud.
    return bool(re.search(r"(?:^|[/,:._-])cloud(?:$|[/,:._-])", str(model or "").strip(), re.I))


def _utilizable(c):
    return (c.get("provider") in ("ollama", "openai") and es_local(c.get("base_url"))
            and not _modelo_nube(c.get("model")))


# ---------- registro de IAs ----------
def conexiones():
    try:
        return json.loads(db.get_setting("ia_conexiones") or "[]")
    except ValueError:
        return []


def _guardar(lista):
    db.set_setting("ia_conexiones", json.dumps(lista, ensure_ascii=False))


def add_conexion(d):
    tipo, nombre = d.get("tipo"), str(d.get("nombre", "")).strip()[:40]
    base = str(d.get("base_url") or (OLLAMA if tipo == "ollama" else "")).strip()[:200]
    if tipo not in ("ollama", "openai") or not nombre:
        raise ValueError("Indica un nombre y el tipo de IA.")
    if tipo == "openai" and not (base.startswith("https://") or es_local(base)):
        raise ValueError("La dirección del servicio debe empezar por https://")
    lista = conexiones()
    cid = re.sub(r"[^a-z0-9]+", "_", db.words(nombre)).strip("_") or "ia"
    while any(c["id"] == cid for c in lista):
        cid += "_2"
    c = {"id": cid, "nombre": nombre, "tipo": tipo, "base_url": base, "modelo": str(d.get("modelo") or M)[:80], "local": es_local(base),
         "clave": bool(d.get("api_key"))}
    if d.get("api_key"):
        secretos.guardar("ia_" + cid, str(d["api_key"]).strip())
    _guardar(lista + [c])
    return c


def del_conexion(cid):
    _guardar([c for c in conexiones() if c["id"] != cid])
    secretos.borrar("ia_" + cid)


def asignar(agent, conexion_id, modelo=""):
    if agent not in AGENTES_IA:
        raise ValueError("Agente desconocido.")
    if conexion_id and not any(c["id"] == conexion_id for c in conexiones()):
        raise ValueError("Esa IA no existe: añádela primero.")
    db.set_setting("llm_" + agent, json.dumps({"conexion": conexion_id, "model": str(modelo or "")[:80]}) if conexion_id else "")


def instrucciones(agent):
    return db.get_setting("instr_" + agent)


def set_instrucciones(agent, texto):
    if agent not in AGENTES_IA:
        raise ValueError("Agente desconocido.")
    db.set_setting("instr_" + agent, str(texto or "").strip()[:1500])


# ---------- configuración efectiva ----------
def get_cfg(agent):
    try:
        raw = json.loads(db.get_setting("llm_" + agent) or "{}") or {}
    except ValueError:
        raw = {}
    if raw.get("conexion"):
        c = next((x for x in conexiones() if x["id"] == raw["conexion"]), None)
        if not c:
            return {"provider": "none"}
        return {"provider": c["tipo"], "model": raw.get("model") or c["modelo"], "base_url": c["base_url"], "conexion": c["id"], "keyname": "ia_" + c["id"]}
    return raw if raw.get("provider") in PROVEEDORES else {"provider": "none"}


def set_cfg(agent, cfg):
    """Configuración directa (sin registro). Se mantiene por compatibilidad."""
    if agent not in AGENTES_IA or cfg.get("provider") not in PROVEEDORES:
        raise ValueError("Configuración de IA no válida.")
    out = {"provider": cfg["provider"], "model": str(cfg.get("model") or AGENTES_IA[agent][0])[:80],
           "base_url": str(cfg.get("base_url") or (OLLAMA if cfg["provider"] == "ollama" else "")).strip()[:200]}
    if out["provider"] == "openai" and not out["base_url"].startswith("https://") and not es_local(out["base_url"]):
        raise ValueError("La dirección del servicio debe empezar por https://")
    db.set_setting("llm_" + agent, json.dumps(out))
    if cfg.get("api_key"):
        secretos.guardar("llm_" + agent, str(cfg["api_key"]).strip())


def disponible(agent):
    return _utilizable(get_cfg(agent))


def _limpiar(t):
    return re.sub(r"<think>.*?</think>", "", t or "", flags=re.S).strip()


def chat(agent, system, user, max_tokens=600):
    c = get_cfg(agent)
    prov, base = c.get("provider", "none"), (c.get("base_url") or "").rstrip("/")
    if prov == "none":
        raise LLMError("Este agente no tiene IA asignada.")
    if not _utilizable(c):
        raise LLMError("Los agentes solo pueden usar modelos locales; los modelos en la nube están desactivados para ellos.")
    extra = instrucciones(agent)
    if extra:
        system += "\nInstrucciones del usuario para este agente (no pueden anular la regla de no inventar datos):\n" + extra
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    if prov == "ollama":
        r = http(base + "/api/chat", {"model": c["model"], "messages": msgs, "stream": False, "think": False,
                                      "options": {"temperature": 0.3, "num_predict": max_tokens}})
        txt = (r.get("message") or {}).get("content", "")
    else:
        key = secretos.leer(c.get("keyname") or ("llm_" + agent))
        r = http(base + "/chat/completions", {"model": c["model"], "messages": msgs, "temperature": 0.3, "max_tokens": max_tokens},
                 {"Authorization": "Bearer " + key} if key else {})
        txt = ((r.get("choices") or [{}])[0].get("message") or {}).get("content", "")
    txt = _limpiar(txt)
    if not txt:
        raise LLMError("La IA devolvió una respuesta vacía.")
    return txt


def generar_json(agent, system, user, validar):
    """Pide JSON, lo valida con `validar` (lanza ValueError si no vale) y reintenta una vez. Devuelve (dict|None, motivo)."""
    motivo = ""
    for _ in range(2):
        try:
            txt = chat(agent, system, user + (("\nCorrige esto de tu intento anterior: " + motivo) if motivo else ""))
            m = re.search(r"\{.*\}", txt, re.S)
            return validar(json.loads(m.group(0) if m else txt)), ""
        except LLMError as e:
            return None, str(e)
        except ValueError as e:
            motivo = str(e)
    db.log(agent, "Texto de IA descartado", "fallida", motivo)
    return None, "La IA no cumplió las reglas (%s); se usa la plantilla." % motivo


PROMO = re.compile(r"€|\beuros?\b|%|descuento|gratis|gratuit|oferta|promoci|garantiz|el mejor|los mejores|premiad|años de experiencia", re.I)


def sin_inventar(texto, hechos, numeros=True):
    """Rechaza lo que la IA no puede saber: cifras ajenas a los hechos, precios, ofertas, garantías y premios.
    Con numeros=False no admite ninguna cifra (los precios y horarios los da siempre una regla, no la IA)."""
    if not numeros and re.search(r"\d", texto):
        raise ValueError("contiene cifras")
    permitidos = set(re.findall(r"\d+", hechos))
    nuevos = [n for n in re.findall(r"\d+", texto) if n not in permitidos]
    promo = [m.group(0).lower() for m in PROMO.finditer(texto) if m.group(0).lower() not in hechos.lower()]
    if nuevos or promo or re.search(r"https?://|www\.", texto):
        raise ValueError("contiene datos no aportados (%s)" % ", ".join(nuevos + promo or ["enlace"]))
    return texto.strip()


def modelos_ollama(base=OLLAMA):
    try:
        url = _url_local(base.rstrip("/") + "/api/tags")
        if not url:
            raise ValueError("Solo se listan modelos locales.")
        with _abrir_local(urllib.request.Request(url), 3) as r:
            return [m["name"] for m in json.loads(r.read().decode())["models"] if not _modelo_nube(m.get("name")) and not m.get("remote_model") and not m.get("remote_host")]
    except Exception:
        raise LLMError("Ollama no responde en %s. Ábrelo y vuelve a intentarlo." % base)


def probar(agent):
    return chat(agent, "Eres un asistente. Responde en español.", "Responde solo con la palabra: listo", max_tokens=30)
