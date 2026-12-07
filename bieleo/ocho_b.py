"""Cliente del 8B MCP oficial: muestra genérica o datos públicos revisados de una ficha."""

import json
import secrets
import threading
import time
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from . import db, pipeline_web

MCP = "https://mcp.8b.com/mcp"
HOST = "mcp.8b.com"
TOOLS = {"explore_designs", "get_design_brief", "generate_site"}
DESIGN_ID = re.compile(r"8b-generated-[0-9]{4}\Z")
PREVIEW_ID = re.compile(r"[A-Za-z0-9]{10}\Z")
FIELD_ID = re.compile(r"(?:[ati][0-9]{1,5}|title|description)\Z")
MAX_REPLY = 1_000_000

# El encargo elige un perfil. Estos valores fijos son lo único que se envía al proveedor.
PERFILES = {
    "peluqueria": (
        "8b-generated-0007", "Demo Salón", "salón de peluquería", "Un estilo a tu medida",
        ("Corte y peinado", "Color", "Cuidado capilar"), "hair salon interior mirror chairs",
    ),
    "restaurante": (
        "8b-generated-0002", "Demo Mesa", "restaurante", "Una mesa para disfrutar",
        ("Carta de ejemplo", "Entrantes", "Postres"), "cozy restaurant dining table",
    ),
    "cafeteria": (
        "8b-generated-0002", "Demo Café", "cafetería", "Una pausa para disfrutar",
        ("Café", "Desayunos", "Repostería"), "cozy cafe coffee pastries",
    ),
    "bienestar": (
        "8b-generated-0007", "Demo Calma", "centro de bienestar", "Tu momento de calma",
        ("Bienestar", "Cuidado personal", "Atención a medida"), "calm wellness studio interior",
    ),
    "suministros": (
        "8b-generated-0018", "Demo Tienda", "tienda de proximidad", "Encuentra tu próxima idea",
        ("Selección de productos", "Novedades", "Compra local"), "small independent shop interior",
    ),
    "estudio": (
        "8b-generated-0003", "Demo Estudio", "estudio profesional", "Ideas que toman forma",
        ("Servicios", "Consultas", "Proyectos"), "creative studio interior workspace",
    ),
}


class RemotoError(Exception):
    pass


class SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _parse_reply(data, id):
    body = data.decode("utf-8-sig")
    if body.lstrip().startswith("{"):
        values = [body]
    else:
        values = []
        for event in re.split(r"\r?\n\r?\n", body):
            lines = [line[5:].lstrip(" ") for line in event.splitlines() if line.startswith("data:")]
            if lines:
                values.append("\n".join(lines))
    for value in values:
        try:
            d = json.loads(value)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("id") != id:
            continue
        if d.get("error") or not isinstance(d.get("result"), dict):
            break
        return d["result"]
    raise RemotoError("8B devolvió una respuesta que no se pudo interpretar.")


def _post(method, params, id=1, timeout=15):
    req = urllib.request.Request(
        MCP,
        data=json.dumps({"jsonrpc": "2.0", "id": id, "method": method, "params": params}).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "AgenteBieleo/1.0",
        },
    )
    try:
        # El proveedor documenta que el protocolo es sin sesiones. No se envían cookies ni credenciales.
        with urllib.request.build_opener(SinRedirecciones).open(req, timeout=timeout) as res:
            data = res.read(MAX_REPLY + 1)
        if len(data) > MAX_REPLY:
            raise RemotoError("La respuesta de 8B era demasiado grande.")
        return _parse_reply(data, id)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise RemotoError("8B limitó o bloqueó esta petición. Puedes seguir con la demo local.") from None
        raise RemotoError("8B respondió con un error HTTP (%s)." % e.code) from None
    except (OSError, UnicodeError) as e:
        raise RemotoError("No se pudo conectar con 8B. Comprueba Internet o usa la demo local.") from e


def _call(name, arguments, timeout=15):
    r = _post("tools/call", {"name": name, "arguments": arguments}, timeout=timeout)
    if r.get("isError"):
        raise RemotoError("8B no aceptó la petición con el formato esperado.")
    data = r.get("structuredContent")
    if isinstance(data, dict):
        return data
    # Compatibilidad con clientes donde el servidor devuelva su resultado como texto JSON.
    for item in r.get("content") or []:
        if not isinstance(item, dict) or item.get("type") != "text":
            continue
        try:
            data = json.loads(str(item.get("text") or ""))
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
        if name == "explore_designs" and isinstance(data, list):
            return {"designs": data}
    raise RemotoError("8B no devolvió datos utilizables para %s." % name)


def _r(estado, mensaje, enlaces=()):
    return {"estado": estado, "mensaje": mensaje, "enlaces": list(enlaces)}


def comprobar():
    """Prueba de solo lectura: jamás solicita una generación."""
    try:
        result = _post("tools/list", {})
        tools = {t.get("name") for t in (result.get("tools") or []) if isinstance(t, dict)}
        if not TOOLS <= tools:
            raise RemotoError("8B no anuncia todas las herramientas necesarias.")
        return _r("lista", "Conexión comprobada. No se ha generado ni compartido ninguna página.")
    except RemotoError as e:
        return _r("no_disponible", str(e))


def _perfil(text):
    s = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    for key, pattern in (
        ("peluqueria", r"pelu|perruquer|barber|corte de pelo"),
        ("cafeteria", r"cafeter|\bcafe\b|panader"),
        ("restaurante", r"restaur|comida|\bbar\b|pizzer"),
        ("bienestar", r"estetica|spa\b|yoga|bienestar|gimnasio|masaje"),
        ("suministros", r"tienda|moda|ropa|boutique|comercio"),
    ):
        if re.search(pattern, s):
            return PERFILES[key]
    return PERFILES["estudio"]


def _candidato(diseno, disponibles):
    disponibles = {
        x["id"] for x in disponibles
        if isinstance(x, dict) and DESIGN_ID.fullmatch(str(x.get("id"))) and isinstance(x["id"], str)
    }
    if diseno in disponibles:
        return diseno
    if "8b-generated-0003" in disponibles:
        return "8b-generated-0003"
    raise RemotoError("8B no ofrece de momento un diseño compatible para esta demostración.")


def _texto(fid, hint, section, site, sector, lema, servicios, *, publico=False):
    h = hint.lower()
    sec = section.lower()
    if fid == "title":
        return "%s · Propuesta web" % site if publico else "%s · Muestra" % site
    if fid == "description":
        return ("Propuesta de diseño para %s. No admite reservas." if publico else
                "Demostración ficticia de una web para %s. No admite reservas.") % sector
    # Limpia valores de ejemplo del diseño sin inventar contactos, datos comerciales ni prueba social.
    if re.search(r"phone|email|address|postal|post code|social (handle|url)|copyright year|price|amount|currency|discount", h):
        return ""
    if "number or figure" in h or re.search(r"testimonial|reviewer|rating|quote from|metric|statistic|count of|team member|teammate|founder name", h):
        return ""
    if "brand name" in h or "wordmark" in h or "site name" in h:
        return site
    if "menu toggle" in h or "menu" in h and fid.startswith("a"):
        return "Menú"
    if "back to the top" in h:
        return "Al inicio"
    if "main navigation" in h or "navigation" in h and fid.startswith("a"):
        return "Menú"
    if "nav link" in h or "link to the" in h:
        for needle, label in (("service", "Servicios"), ("princip", "Valores"), ("about", "Acerca de"), ("contact", "Contacto"), ("faq", "Preguntas"), ("team", "Equipo"), ("gallery", "Galería")):
            if needle in h:
                return label
        return "Inicio"
    if re.search(r"booking|book now|reservation", h):
        return ""
    if "placeholder" in h or "submit" in h or "input" in h or "newsletter" in sec:
        return ""
    if "hero" in sec and ("heading" in h or "headline" in h or "display" in h or "title" in h):
        return lema
    if ("service" in h or "offer" in h) and re.search(r"heading|title|name|card", h) and "description" not in h:
        index = re.search(r"(?:service|line|card) (?:line )?([1-9])", h)
        return servicios[(int(index[1]) - 1) % len(servicios)] if index else "Servicios"
    if "contact" in sec and ("description" in h or "intro" in h or "text" in h):
        return "Muestra sin canal de contacto."
    if "tagline" in h:
        return lema
    if ("description" in h or "paragraph" in h) and any(t in sec for t in ("about", "hero", "service", "intro")):
        return ("Propuesta de diseño para %s." if publico else
                "Ejemplo de presentación de %s. Contenido ilustrativo.") % sector
    if "button" in h or "call to action" in h:
        return "Ver la muestra"
    if "heading" in h or "title" in h:
        for needle, label in (("service", "Servicios"), ("hero", lema), ("gallery", "Inspiración"), ("about", "La propuesta"), ("faq", "Preguntas"), ("contact", "Contacto")):
            if needle in sec:
                return label
        return ""
    if "hero" in sec:
        return "Propuesta no publicada" if publico else "Demostración ficticia"
    return ""


def _cuerpo(perfil, brief, design_id, *, publico=False):
    _, site, sector, lema, servicios, imagen = perfil
    texts, images = {}, {}
    for section in brief.get("sections") or []:
        if not isinstance(section, dict):
            continue
        for f in section.get("fields") or []:
            if not isinstance(f, dict) or not FIELD_ID.fullmatch(str(f.get("id"))):
                continue
            fid = f["id"]
            if not isinstance(f.get("max"), int) or f["max"] < 0:
                continue
            value = _texto(fid, str(f.get("hint") or ""), str(section.get("section") or ""), site, sector, lema, servicios, publico=publico)
            if isinstance(f.get("word"), int) and f["word"] > 0 and any(len(w) > f["word"] for w in value.split()):
                value = "Demo" if f["word"] >= 4 else ""
            texts[fid] = value[: min(f["max"], 3000)].rstrip()
    if not texts:
        raise RemotoError("No se pudo leer el diseño de 8B.")
    # Reutiliza una búsqueda visual genérica (nunca datos del encargo original).
    for f in brief.get("images") or []:
        if isinstance(f, dict) and re.fullmatch(r"i[0-9]{1,5}", str(f.get("id"))):
            images[f["id"]] = {"query": imagen, "alt": "Imagen ilustrativa"}
    return {"design_id": design_id, "site_name": site, "language": "es", "texts": texts, "images": images}


def _enlaces(data):
    id = data.get("id")
    if not isinstance(id, str) or not PREVIEW_ID.fullmatch(id):
        return []
    out = []
    for tipo, key, path in (("vista_previa", "preview_url", "p"), ("descarga", "download_url", "download")):
        # Comparación literal y enlace reconstruido no aceptan userinfo, puertos, parámetros ni redirecciones arbitrarias.
        url = "https://%s/%s/%s" % (HOST, path, id)
        if data.get(key) == url:
            out.append({"tipo": tipo, "url": url})
    return out


def generar(d):
    if not isinstance(d, dict) or d.get("confirmado") is not True:
        raise ValueError("Confirma el envío: cualquiera con el enlace temporal de 8B podrá abrir la muestra.")
    encargo = d.get("encargo")
    if not isinstance(encargo, str) or not encargo.strip() or len(encargo) > 500:
        raise ValueError("Indica en hasta 500 caracteres un tipo de negocio ficticio para la muestra.")
    return _generar(_perfil(encargo))


def _generar(perfil, *, publico=False):
    try:
        catalogo = _call("explore_designs", {}).get("designs") or []
        diseno = _candidato(perfil[0], catalogo)
        brief = _call("get_design_brief", {"design_id": diseno, "language": "es"})
        params = _cuerpo(perfil, brief, diseno, publico=publico)
    except RemotoError as e:
        return _r("no_disponible", str(e))
    try:
        # No se reintenta: generate_site crea una vista nueva incluso si se pierde su respuesta.
        resultado = _call("generate_site", params, timeout=35)
    except RemotoError as e:
        return _r("no_disponible", "%s No se obtuvo confirmación de creación; no se reintentó." % e)
    links = _enlaces(resultado)
    if not links:
        return _r("sin_enlace", "8B respondió, pero no se obtuvo un enlace verificable. No se repitió la creación.")
    msg = ("Propuesta en 8B" if publico else "Muestra ficticia en 8B") + (
        " visible para quien tenga el enlace. No se publica en tu dominio ni admite reservas.")
    if resultado.get("warnings"):
        msg += " 8B avisó de limitaciones de diseño o imágenes. Revisa la vista previa."
    return _r("lista", msg, links)


# Approval is one-use and bound to the exact data displayed for one CRM record.
_PREPARADOS = {}
_PREPARADOS_LOCK = threading.Lock()
_TTL = 600


def _dato_publico(value, limit):
    t = " ".join(str(value or "").split())
    # No contact details, links, markup or structured metadata in the public design fields.
    if re.search(r"[@<>{}\[\]]|https?\s*:|www\.|(?:\d[\s().+\-]*){6,}|[€$£]", t, re.I):
        return ""
    return "".join(c for c in t if c.isalnum() or c in " .,'’&+·-/()").strip()[:limit]


def _perfil_ficha(bid, modo):
    negocio = pipeline_web.negocio(bid)
    p = _perfil(negocio["activity"] or "")
    if modo == "muestra":
        return p
    if modo != "publico":
        raise ValueError("Elige muestra genérica o datos públicos.")
    nombre = _dato_publico(negocio["name"], 75)
    if not nombre:
        raise ValueError("El nombre no se puede enviar sin incluir datos excluidos. Usa la muestra genérica.")
    servicios = tuple(dict.fromkeys(t for x in pipeline_web.ficha_util(bid).get("servicios", [])[:8]
                                   if (t := _dato_publico(x, 110))))
    return (p[0], nombre, p[2], nombre, servicios or ("Consultar servicios",), p[5])


def preparar_ficha(bid, modo):
    perfil = _perfil_ficha(bid, modo)
    clave = secrets.token_urlsafe(24)
    ahora = time.monotonic()
    with _PREPARADOS_LOCK:
        for k in tuple(_PREPARADOS):
            if ahora - _PREPARADOS[k][0] > _TTL:
                del _PREPARADOS[k]
        if len(_PREPARADOS) >= 128:
            _PREPARADOS.pop(next(iter(_PREPARADOS)))
        _PREPARADOS[clave] = (ahora, bid, modo, perfil)
    return {"token": clave, "modo": modo, "nombre": perfil[1], "sector": perfil[2], "titular": perfil[3],
            "servicios": list(perfil[4]), "busqueda_imagenes": perfil[5]}


def propuesta_ficha(bid):
    fila = db.q("SELECT data FROM propuestas_8b WHERE business_id=?", (bid,))
    if not fila:
        return {}
    try:
        datos = json.loads(fila[0]["data"])
        return {**datos, "enlaces": _enlaces(datos["remoto"])}
    except (ValueError, KeyError, TypeError):
        return {}


def generar_ficha(bid, peticion):
    if not isinstance(peticion, dict) or peticion.get("confirmado") is not True:
        raise ValueError("Revisa los datos y autoriza el envío a 8B.")
    token = peticion.get("token")
    if not isinstance(token, str):
        raise ValueError("Prepara y revisa primero la propuesta.")
    with _PREPARADOS_LOCK:
        aprobacion = _PREPARADOS.get(token)
        if not aprobacion or aprobacion[1] != bid or time.monotonic() - aprobacion[0] > _TTL:
            raise ValueError("La revisión caducó o ya se usó. Prepara otra antes de enviar.")
        _PREPARADOS.pop(token)
    _, _, modo, perfil = aprobacion
    if perfil != _perfil_ficha(bid, modo):
        raise ValueError("La ficha cambió. Vuelve a revisar qué se enviará.")
    resultado = _generar(perfil, publico=modo == "publico")
    if resultado.get("estado") != "lista":
        return resultado
    urls = {x["tipo"]: x["url"] for x in resultado["enlaces"]}
    una_url = next(iter(urls.values()))
    remoto = {"id": una_url.rsplit("/", 1)[-1],
              "preview_url": urls.get("vista_previa"), "download_url": urls.get("descarga")}
    d = {"remoto": remoto, "modo": modo, "creada": time.strftime("%Y-%m-%d")}
    db.ex("INSERT INTO propuestas_8b(business_id,data) VALUES(?,?) ON CONFLICT(business_id) DO UPDATE SET data=excluded.data",
          (bid, json.dumps(d, ensure_ascii=False)))
    return resultado
