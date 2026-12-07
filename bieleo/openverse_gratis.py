"""Búsqueda opt-in de fotografías de Openverse, sin descargas ni persistencia."""
import ipaddress
import json
import re
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


_API = "https://api.openverse.org/v1/images/"
_MAX_RESPUESTA = 512 * 1024
_MAX_RESULTADOS = 8
_CONSULTA_MAX = 120
_LICENCIAS_FIJAS = {
    "cc0": ("CC0 1.0", "publicdomain/zero/1.0"),
    "pdm": ("Marca de dominio público 1.0", "publicdomain/mark/1.0"),
}
_LICENCIAS_CC = frozenset({"1.0", "2.0", "2.5", "3.0", "4.0"})
_HOST_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+\Z")
_AVISO = (
    "Son resultados de un catálogo, no una autorización. Antes de usar una foto, "
    "comprueba en la página original quién la publicó y su licencia vigente. "
    "Para CC BY conserva el crédito y avisa si la modificas. No uses personas o "
    "marcas como si respaldaran tu negocio. La marca de dominio público no es una licencia."
)


class ErrorOpenverse(ValueError):
    """Mensaje de búsqueda apto para mostrarse al usuario."""


class _SinRedirecciones(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, "Redirección no admitida", headers, fp)


def _texto(value, limite):
    if not isinstance(value, str):
        return ""
    limpio = "".join(c for c in value if not unicodedata.category(c).startswith("C"))
    return " ".join(limpio.split())[:limite]


def _enlace(value, *, permitir_http=False):
    """Filtra enlaces para mostrarlos, nunca abre ni comprueba un enlace de resultado."""
    if not isinstance(value, str) or not value or len(value) > 1024:
        return ""
    if any(c.isspace() or unicodedata.category(c).startswith("C") for c in value) or "\\" in value:
        return ""
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").encode("idna").decode("ascii").lower()
        if (parts.scheme not in ({"https", "http"} if permitir_http else {"https"})
                or parts.username is not None or parts.password is not None
                or parts.port is not None or not _HOST_RE.fullmatch(host)
                or host.endswith((".local", ".localhost", ".internal", ".invalid", ".test"))):
            return ""
        # No direcciones IP ni otras formas numéricas de IPv4 interpretadas por el navegador.
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if host.rsplit(".", 1)[-1].isdecimal() or host.rsplit(".", 1)[-1].startswith("0x"):
                return ""
        else:
            return ""
        return urlunsplit(("https", host, parts.path or "/", parts.query, parts.fragment))
    except (ValueError, UnicodeError):
        return ""


def _licencia(item):
    codigo = item.get("license")
    if not isinstance(codigo, str):
        return None
    informado = _enlace(item.get("license_url"), permitir_http=True)
    if not informado:
        return None
    parts = urlsplit(informado)
    if parts.hostname not in {"creativecommons.org", "www.creativecommons.org"} or parts.query or parts.fragment:
        return None
    ruta = parts.path.strip("/")
    if codigo in _LICENCIAS_FIJAS:
        nombre, esperada = _LICENCIAS_FIJAS[codigo]
        if ruta != esperada:
            return None
    elif codigo == "by":
        partes = ruta.split("/")
        if (len(partes) not in {3, 4} or partes[:2] != ["licenses", "by"]
                or partes[2] not in _LICENCIAS_CC):
            return None
        version = partes[2]
        if len(partes) == 4:
            if version == "4.0" or not re.fullmatch(r"[a-z]{2}(?:-[a-z]{2,3})?", partes[3]):
                return None
        if item.get("license_version") not in (None, "", version):
            return None
        nombre = "CC BY " + version + ((" " + partes[3].upper()) if len(partes) == 4 else "")
    else:
        return None
    return nombre, "https://creativecommons.org/" + ruta + "/"


def _resultado(item):
    if not isinstance(item, dict) or item.get("mature") is not False:
        return None
    referencia = _enlace(item.get("foreign_landing_url"), permitir_http=True)
    licencia = _licencia(item)
    if not referencia or not licencia:
        return None
    titulo = _texto(item.get("title"), 160) or "Foto sin título"
    autor = _texto(item.get("creator"), 120)
    if item.get("license") == "by" and not autor:
        # No se recomienda una obra con atribución obligatoria que no podamos preparar.
        return None
    nombre, url_licencia = licencia
    return {
        "titulo": titulo,
        "autor": autor or "No identificado por Openverse",
        "url_autor": _enlace(item.get("creator_url"), permitir_http=True),
        "url_fuente": referencia,
        "licencia": nombre,
        "url_licencia": url_licencia,
        "atribucion": f"«{titulo}»{f', de {autor}' if autor else ''}. Fuente: {referencia}. {nombre}: {url_licencia}",
    }


def buscar(query, *, abrir=None):
    """Busca por tema, devuelve resultados y una advertencia; nada se guarda."""
    consulta = " ".join(query.split()) if isinstance(query, str) and len(query) <= 500 else ""
    if not consulta or len(consulta) > _CONSULTA_MAX or any(unicodedata.category(c).startswith("C") for c in consulta):
        raise ErrorOpenverse("Escribe un tema para buscar, de hasta 120 caracteres.")
    if re.search(r"https?://|[^\s@]+@[^\s@]+\.[^\s@]+", consulta, flags=re.IGNORECASE):
        raise ErrorOpenverse("Busca por tema, sin correos ni enlaces privados.")
    parametros = urlencode({
        "q": consulta, "license": "cc0,pdm,by", "mature": "false",
        "category": "photograph", "filter_dead": "true", "page_size": "18",
    })
    peticion = Request(_API + "?" + parametros, headers={
        "Accept": "application/json",
        "User-Agent": "AgenteBieleo/1.0 (busqueda manual)",
    })
    if abrir is None:
        abrir = build_opener(_SinRedirecciones()).open
    try:
        with abrir(peticion, timeout=8) as respuesta:
            content_type = respuesta.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                raise ErrorOpenverse("Openverse no devolvió resultados en el formato esperado.")
            raw = respuesta.read(_MAX_RESPUESTA + 1)
        if len(raw) > _MAX_RESPUESTA:
            raise ErrorOpenverse("Openverse ha devuelto demasiados datos. Prueba una búsqueda más concreta.")
        data = json.loads(raw)
    except HTTPError as exc:
        exc.close()
        if exc.code == 429:
            raise ErrorOpenverse("Openverse limita las búsquedas gratuitas. Espera un poco y vuelve a probar.") from None
        raise ErrorOpenverse("Openverse no está disponible ahora. Prueba más tarde.") from None
    except (URLError, OSError):
        raise ErrorOpenverse("No se pudo conectar con Openverse. Comprueba internet y vuelve a probar.") from None
    except (UnicodeError, json.JSONDecodeError):
        raise ErrorOpenverse("Openverse devolvió una respuesta ilegible. Vuelve a probar.") from None
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ErrorOpenverse("Openverse no devolvió una lista de fotos válida.")
    lista, vistos = [], set()
    for item in data["results"]:
        resultado = _resultado(item)
        if resultado and resultado["url_fuente"] not in vistos:
            vistos.add(resultado["url_fuente"])
            lista.append(resultado)
        if len(lista) >= _MAX_RESULTADOS:
            break
    return {"resultados": lista, "aviso": _AVISO}
