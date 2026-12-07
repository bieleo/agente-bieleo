"""Referencia manual a Google Maps, nunca una fuente de datos ni un cliente HTTP."""
import re
from datetime import date
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from . import db

HOSTS = {"www.google.com", "google.com", "www.google.es", "google.es"}
BASE = "https://www.google.com"
PATH_ERROR = ("Abre la ficha en Google Maps y copia su dirección completa del navegador "
              "(no el enlace corto de Compartir). Debe ser la ficha de esa sucursal, no una búsqueda general.")
MAP_DATA = r"data=[!A-Za-z0-9_%:+=.,;~-]{3,1700}"
MAP_COORD = r"@-?\d+(?:\.\d+)?,-?\d+(?:\.\d+)?,[\d.a-zA-Z,-]{1,35}"


def _texto(v):
    return " ".join(str(v or "").split())


def url_busqueda(nombre, direccion, barrio=""):
    """Búsqueda oficial sin clave; no se guarda ni confirma automáticamente."""
    nombre, direccion, barrio = map(_texto, (nombre, direccion, barrio))
    if not nombre:
        return ""
    consulta = ", ".join(filter(None, (nombre[:150], direccion[:180], barrio[:80])))
    # Al importar fuera de Barcelona, respetar el domicilio del registro.
    if not direccion and not barrio:
        consulta += ", Barcelona"
    return BASE + "/maps/search/?" + urlencode({"api": "1", "query": consulta})


def _directa(v):
    if not isinstance(v, str):
        raise ValueError(PATH_ERROR)
    url = v.strip()
    if not url or len(url) > 2048 or re.search(r"[\\\x00-\x20\x7f]", url):
        raise ValueError(PATH_ERROR)
    try:
        p = urlsplit(url)
        if p.scheme != "https" or p.netloc.lower() not in HOSTS:
            raise ValueError(PATH_ERROR)
        if p.path in ("/maps/search/", "/maps/search"):
            q = parse_qs(p.query, keep_blank_values=True, max_num_fields=12)
            if set(q) != {"api", "query", "query_place_id"} or q["api"] != ["1"] or any(len(x) != 1 for x in q.values()):
                raise ValueError(PATH_ERROR)
            pid, nombre = q["query_place_id"][0], q["query"][0]
            if not re.fullmatch(r"[a-zA-Z0-9_-]{10,250}", pid) or not _texto(nombre) or len(nombre) > 350 or re.search(r"[\x00-\x1f\x7f]", nombre):
                raise ValueError(PATH_ERROR)
            return BASE + "/maps/search/?" + urlencode({"api": "1", "query": _texto(nombre), "query_place_id": pid})
        # The location alone is not a branch identifier. Require the pasted Maps
        # place URL's data segment, not a slug-only/coordinates-only search result.
        m = re.fullmatch(r"/maps/place/([^/]{1,525})(?:/(" + MAP_COORD + r"))?/(" + MAP_DATA + r")/?", p.path)
        if not m:
            raise ValueError(PATH_ERROR)
        slug, coord, data = m.groups()
        slug_decoded = unquote(slug, errors="strict")
        data_decoded = unquote(data, errors="strict")
        # Browser-copied Maps URLs often end in !16s%2Fg%2F<entity>; keep
        # those slashes encoded and allow them only inside known entity IDs.
        data_valid = re.sub(r"(?<=s)/[gm]/[A-Za-z0-9_-]+(?=!|$)", "entity", data_decoded)
        if (slug_decoded in (".", "..") or re.search(r"[\\/\x00-\x1f\x7f]", slug_decoded)
                or "%" in data_valid or not re.fullmatch(MAP_DATA, data_valid)):
            raise ValueError(PATH_ERROR)
        # Reconstruct a fixed first-party destination. Strip tracking, fragments,
        # redirects and any other query parameters supplied by the browser.
        slug = quote(slug_decoded, safe="+,-._~()")
        return BASE + "/maps/place/" + slug + "/" + ((coord + "/") if coord else "") + quote(data_decoded, safe="!_=.,;~:+-")
    except (ValueError, UnicodeError) as exc:
        raise ValueError(PATH_ERROR) from exc


def _negocio(bid):
    rows = db.q("SELECT name,address,neighborhood FROM businesses WHERE id=?", (bid,))
    if not rows:
        raise LookupError("Negocio no encontrado.")
    return rows[0]


def estado(bid):
    with db.LOCK:
        b = _negocio(bid)
        nombre, direccion = _texto(b["name"]), _texto(b["address"])
        rows = db.q("SELECT nombre,direccion,url,confirmada FROM google_ficha_refs WHERE business_id=?", (bid,))
        r = rows[0] if rows and (rows[0]["nombre"], rows[0]["direccion"]) == (nombre, direccion) else {}
        return {"nombre": nombre, "direccion": direccion, "url_busqueda": url_busqueda(nombre, direccion, b["neighborhood"]),
                "direccion_confirmable": bool(db.direccion_sucursal(direccion)),
                "referencia": r.get("url", ""), "confirmada": bool(r), "fecha_confirmacion": r.get("confirmada", "")}


def guardar(bid, datos):
    if not isinstance(datos, dict):
        raise ValueError("Confirmación no válida.")
    with db.LOCK:
        b = _negocio(bid)
        if datos.get("borrar") is True:
            db.ex("DELETE FROM google_ficha_refs WHERE business_id=?", (bid,))
            return estado(bid)
        nombre, direccion = _texto(b["name"]), _texto(b["address"])
        if not db.direccion_sucursal(direccion):
            raise ValueError("Añade primero la dirección exacta (calle y número) de esta sucursal en el CRM.")
        if datos.get("confirmar_sucursal") is not True:
            raise ValueError("Confirma que el enlace corresponde al negocio y a la dirección exacta de esta sucursal.")
        if ("direccion" in datos and _texto(datos["direccion"]) != direccion or
                "nombre" in datos and _texto(datos["nombre"]) != nombre):
            raise ValueError("Cambió el negocio o su dirección. Revisa de nuevo la sucursal antes de confirmar.")
        link = _directa(datos.get("url"))
        db.ex("""INSERT INTO google_ficha_refs(business_id,nombre,direccion,url,confirmada) VALUES(?,?,?,?,?)
                 ON CONFLICT(business_id) DO UPDATE SET nombre=excluded.nombre,direccion=excluded.direccion,
                 url=excluded.url,confirmada=excluded.confirmada""", (bid, nombre, direccion, link, date.today().isoformat()))
        return estado(bid)
