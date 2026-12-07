"""Descubrimiento prudente: devuelve indicios; no visita, confirma ni guarda webs."""
import http.client
import json
import re
import sqlite3
import unicodedata
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from . import completar, db

AJUSTE = "web_candidatas_searxng_puerto_v1"
MAX_RESPUESTA = 400_000
TIMEOUT = 4
_SECTOR = {"peluqueria", "peluquerias", "barberia", "barbershop", "salon", "centro", "barcelona", "bcn",
           "restaurante", "restaurant", "clinica", "estetica", "fisio", "veterinario", "taller"}
_NOMBRE_RELLENO = _SECTOR | {"de", "del", "la", "el", "los", "las", "d", "l", "y", "of", "the", "and", "by", "sl"}
_CALLE_RELLENO = {"de", "d", "del", "dels", "deis", "l", "la", "les", "el", "els", "los", "las", "en"}
_VIAS = {alias: grupo[0] for grupo in (
    ("calle", "carrer", "c"),
    ("avenida", "avinguda", "avda", "av"),
    ("paseo", "passeig", "pso", "pg"),
    ("ronda",),
    ("rambla", "rbl"),
    ("plaza", "placa", "pl"),
    ("travesera", "travessera", "trav"),
    ("pasaje", "passatge"),
    ("carretera", "ctra"),
) for alias in grupo}
_NUM = r"\d{1,4}[a-z]?"
_PUERTAS = re.compile(rf"\b({_NUM})(?:\s*[-–—/]\s*({_NUM}))?\b")
_DNS = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_RESERVAS = {"salonkee.es", "salonkee.com", "setmore.com", "easyweek.es", "easyweek.io", "acures.es", "simplybook.me",
             "app.acuityscheduling.com", "shore.com", "agenda-pro.com", "agendapro.com", "zappysoftware.com",
             "reservaonline.com", "reservas.rest", "hazunareserva.com"}
_SOCIAL = {"instagram.com", "facebook.com", "fb.com", "tiktok.com", "wa.me", "whatsapp.com",
           "youtube.com", "youtu.be", "x.com", "twitter.com", "linkedin.com", "pinterest.com", "linktr.ee", "beacons.ai"}
_DIRECTORIO = {"google.com", "google.es", "google.cat", "maps.app.goo.gl", "apple.com", "bing.com", "yelp.es", "yelp.com",
               "paginasamarillas.es", "tripadvisor.es", "tripadvisor.com", "barcelona.cat", "cylex.es", "cylex.com",
               "foursquare.com", "opentable.com", "informa.es", "einforma.com", "empresite.eleconomista.es", "qdz.es",
               "nicelocal.es", "nicelocal.com", "locanto.es", "11870.com", "guiaspain.com", "waze.com", "openstreetmap.org"}
_SHORT = {"t.co", "bit.ly", "tinyurl.com", "linko.me", "goo.gl", "ow.ly", "shorturl.at",
          "nip.io", "sslip.io", "localtest.me", "lvh.me"}
_ORDEN = {"web": 0, "reservas": 1, "social": 2, "directorio": 3}
_ADR_ORDEN = {"direccion_exacta": 0, "sin_direccion": 1, "conflicto_direccion": 2}


def _puerto():
    try:
        p = int(db.get_setting(AJUSTE, ""))
        return p if 1024 <= p <= 65535 else None
    except (ValueError, TypeError, sqlite3.Error):
        return None


def estado():
    puerto = _puerto()
    return {
        "configurado": puerto is not None, "puerto": puerto,
        "mensaje": (
            "SearXNG local configurado. No se comprueba la conexión hasta buscar. "
            "Solo se envían nombre y dirección públicos a los motores configurados."
            if puerto else "SearXNG no está configurado. Se buscan coincidencias del Overture importado y puedes abrir una búsqueda manual."
        ),
    }


def configurar(d):
    if not isinstance(d, dict) or set(d) != {"puerto"}:
        raise ValueError("Indica solo el puerto de tu SearXNG local (o desactiva la conexión).")
    p = d["puerto"]
    if p is not None and (type(p) is not int or not 1024 <= p <= 65535):
        raise ValueError("El puerto debe ser un entero entre 1024 y 65535; por ejemplo, 8878.")
    db.set_setting(AJUSTE, "" if p is None else str(p))
    return estado()


class _Texto(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.partes = []

    def handle_data(self, data):
        self.partes.append(data)


def _texto(s, n=500):
    if not isinstance(s, str):
        return ""
    p = _Texto()
    p.feed(s[:n * 4])
    p.close()
    return " ".join(" ".join(p.partes).split())[:n]


def _plano(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def _palabras(s):
    return re.findall(r"[a-z0-9]+", _plano(s))


def _limpiar_consulta(s, maximo):
    if not isinstance(s, str):
        return ""
    # No operadores de búsqueda, etiquetas HTML, correos ni paquetes de datos del CRM.
    s = _texto(s, maximo)
    s = re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "", s)
    return " ".join(re.sub(r"""[<>"'\x00-\x1f\x7f!:@#*]""", " ", s).split())[:maximo]


def _sin_tipo(street):
    tokens = [x for x in _palabras(street) if x not in _CALLE_RELLENO]
    if tokens and tokens[0] in _VIAS:
        tokens.pop(0)
    return tokens


def _direccion(direccion):
    """Calles españolas/catalanas habituales. No interpreta números de teléfono o código postal."""
    raw = _plano(direccion)
    for m in _PUERTAS.finditer(raw):
        uno, dos = m.groups()
        if uno.startswith("0") or (dos and dos.startswith("0")):
            continue
        antes = raw[:m.start()].strip(" #º.,")
        # No uses como portal fragmentos de una referencia o unos datos de contacto.
        if antes.endswith(("tel", "telefono", "cp", "codigo postal", "local", "planta")):
            continue
        antes = re.split(r"\s+(?:n|no|num|numero)\s*$", antes, maxsplit=1)[0].rstrip(" º.º,")
        tokens = _sin_tipo(antes)
        if not tokens or any(x.isdigit() for x in tokens) or len(tokens) > 10:
            continue
        return tuple(tokens), (uno, dos)
    return (), (None, None)


def _numeros_para(calle, texto, tipo_via):
    """Busca número pegado a la misma calle, no cualquier cifra del extracto."""
    plano = _plano(texto)
    pe = r"\b" + r"[ .,'’/\-]+(?:(?:de|d|del|dels|l|la|les|el|els|los|las)[ .,'’/\-]+)*".join(map(re.escape, calle))
    pe += rf"[ .,/#]+(?:(?:numero|n[uú]m|n[º°o]?)\s*[.°º#]?\s*)?({_NUM})(?:\s*[-–—/]\s*({_NUM}))?\b"
    coincidentes, otras_vias = set(), set()
    for m in re.finditer(pe, plano):
        if (m.group(1).startswith("0") or (m.group(2) or "~").startswith("0")
                or re.match(r"[ \t]*(?:[€$%]|euros?\b|horas?\b|personas?\b)", plano[m.end():m.end() + 16])):
            continue
        antes = [x for x in _palabras(plano[max(0, m.start() - 70):m.start()]) if x not in _CALLE_RELLENO]
        tipo_enc = _VIAS.get(antes[-1]) if antes else None
        if tipo_via and tipo_enc and tipo_enc != tipo_via:
            otras_vias.add(tipo_enc)
        else:
            coincidentes.add(m.groups())
    return coincidentes, otras_vias


def _tipo_via(direccion):
    partes = [x for x in _palabras(direccion) if x not in _CALLE_RELLENO]
    return _VIAS.get(partes[0]) if partes else None


def _direccion_resultado(objetivo, texto, direccion_explicita=""):
    calle, puerta = _direccion(objetivo)
    if not calle:
        return "sin_direccion", "Falta una calle con número en la ficha que pueda contrastarse."
    tipo_via = _tipo_via(objetivo)
    otras_vias = set()
    if direccion_explicita:
        candidata, numero = _direccion(direccion_explicita)
        tipo_explicito = _tipo_via(direccion_explicita)
        if candidata and (candidata != calle or (tipo_via and tipo_explicito and tipo_via != tipo_explicito)):
            return "conflicto_direccion", "La ficha de la fuente indica otra calle: " + direccion_explicita[:170] + "."
        numeros = {numero} if candidata and numero[0] else set()
    else:
        numeros, otras_vias = _numeros_para(calle, texto, tipo_via)
    if otras_vias:
        if numeros:
            return "sin_direccion", "El resultado mezcla vías distintas con el mismo nombre; revisa la sucursal."
        return "conflicto_direccion", f"La fuente muestra {'/'.join(sorted(otras_vias))}, no {tipo_via}, para esa vía."
    if numeros == {puerta}:
        etiqueta = "-".join(x for x in puerta if x)
        return "direccion_exacta", f"El resultado menciona la misma calle y el número {etiqueta}; comprueba el local al abrirlo."
    if len(numeros) > 1:
        return "sin_direccion", "Se mencionan varios números de esa calle. Puede ser una página con varias sucursales."
    if numeros:
        otra = next(iter(numeros))
        etiqueta = "-".join(x for x in otra if x)
        if otra[1] or puerta[1]:
            return "sin_direccion", f"La fuente muestra {etiqueta}, pero no concuerda exactamente el número o rango de la ficha."
        return "conflicto_direccion", f"La fuente muestra el número {etiqueta}, no el {puerta[0]} de esta ficha."
    return "sin_direccion", "El resultado no demuestra que corresponda a esta dirección y número."


def _pertenece(host, dominios):
    return any(host == d or host.endswith("." + d) for d in dominios)


def _link(raw):
    if not isinstance(raw, str) or not re.match(r"^https?://", raw, re.I):
        return ""
    u = completar.url_publica(raw)
    if not u:
        return ""
    p = urlsplit(u)
    h = p.hostname or ""
    if (h.endswith((".localhost", ".local", ".internal", ".invalid", ".test", ".onion", ".lan", ".home", ".example"))
            or not all(_DNS.fullmatch(label) for label in h.split("."))
            or h.rsplit(".", 1)[-1] in {"localhost", "local", "internal", "invalid", "test", "onion", "lan", "home", "example"}
            or _pertenece(h, _SHORT)):
        return ""
    if _pertenece(h, _DIRECTORIO) and p.path.startswith(("/url", "/ck/", "/aclick", "/redirect")):
        return ""
    try:
        q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True, max_num_fields=24)
             if not k.lower().startswith("utm_") and k.lower() not in {"gclid", "fbclid", "msclkid"}]
    except ValueError:
        return ""
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(q), ""))


def _tipo(url):
    h = urlsplit(url).hostname or ""
    if completar.proveedor(url) or _pertenece(h, _RESERVAS):
        return "reservas"
    if _pertenece(h, _SOCIAL):
        return "social"
    if _pertenece(h, _DIRECTORIO):
        return "directorio"
    return "web"


def _marca(nombre):
    palabras = _palabras(nombre)
    significativas = [p for p in palabras if p not in _NOMBRE_RELLENO]
    return significativas or palabras


def _parece_marca(nombre, titulo, url, tipo):
    marca = _marca(nombre)
    if not marca:
        return False
    p = urlsplit(url)
    tags = set(_palabras(titulo) + _palabras(p.path) + (_palabras(p.hostname or "") if tipo == "web" else []))
    if len(marca) == 1 and len(marca[0]) <= 3:
        return _palabras(titulo) == _palabras(nombre) or (p.hostname or "").removeprefix("www.").split(".")[0] == marca[0]
    if all(p in tags for p in marca):
        return True
    if tipo != "web":
        return False
    host = "".join(_palabras((p.hostname or "").removeprefix("www.").split(".", 1)[0]))
    etiquetas = {"".join(marca), "".join(_palabras(nombre))}
    return any(len(t) >= 4 and (host == t or host in {t + "bcn", t + "barcelona", "peluqueria" + t}) for t in etiquetas)


def _candidata(nombre, direccion, raw_url, titulo, extracto, fuente, direccion_explicita=""):
    url = _link(raw_url)
    if not url:
        return None
    titulo = _texto(titulo, 180)
    tipo = _tipo(url)
    if not _parece_marca(nombre, titulo, url, tipo):
        return None
    extracto = _texto(extracto, 650)
    evidencia, motivo = _direccion_resultado(direccion, " | ".join((titulo, extracto)), direccion_explicita)
    if tipo == "reservas":
        motivo += " El enlace no prueba que se puedan reservar citas online."
    return {"url": url, "titulo": titulo or (urlsplit(url).hostname or ""), "tipo": tipo,
            "coincidencia": evidencia, "motivo": motivo, "fuente": fuente}


def _overture(nombre, direccion):
    marca = _marca(nombre)
    if not marca:
        return []
    original = re.findall(r"[^\W_]+", nombre, re.UNICODE)
    bases = sorted({w for w in original if _plano(w) in marca} | set(marca), key=lambda x: (-len(x), x))[:5]
    bases = [b for b in bases if len(b) >= 3]
    if not bases:
        return []
    filtro = " OR ".join("nombre LIKE ? COLLATE NOCASE" for _ in bases)
    try:
        filas = db.q("SELECT nombre,direccion,web FROM overture_places "
                     "WHERE web <> '' AND coalesce(estado,'') NOT IN ('permanently_closed','temporarily_closed') "
                     f"AND ({filtro}) ORDER BY CASE WHEN lower(nombre)=lower(?) THEN 0 ELSE 1 END, id LIMIT 150",
                     (*[f"%{b}%" for b in bases], nombre))
    except sqlite3.Error:
        return []
    out = []
    for fila in filas:
        # A local Overture hit must match the imported name, not merely its URL.
        if not set(marca) <= set(_palabras(fila.get("nombre") or "")):
            continue
        c = _candidata(nombre, direccion, fila.get("web"), fila.get("nombre"), "", "Overture importado",
                       _texto(fila.get("direccion"), 210))
        if c:
            out.append(c)
    return out


class _NoDisponible(Exception):
    pass


def _searxng(puerto, consulta):
    # Fixed loopback endpoint. No proxy settings, DNS, external URLs, redirects or auth.
    conexion = http.client.HTTPConnection("127.0.0.1", puerto, timeout=TIMEOUT)
    try:
        params = urlencode({"q": consulta, "format": "json", "categories": "general",
                            "language": "es", "safesearch": 1})
        conexion.request("GET", "/search?" + params, headers={"Accept": "application/json", "User-Agent": "AgenteBieleo"})
        res = conexion.getresponse()
        if res.status == 403:
            raise _NoDisponible("SearXNG rechazó JSON. Activa json en search.formats de settings.yml.")
        if res.status != 200 or "application/json" not in res.getheader("Content-Type", "").lower():
            raise _NoDisponible("El servicio local no devolvió resultados JSON de SearXNG; no se siguieron redirecciones.")
        bytes_ = res.read(MAX_RESPUESTA + 1)
        if len(bytes_) > MAX_RESPUESTA:
            raise _NoDisponible("SearXNG devolvió una respuesta demasiado grande.")
        data = json.loads(bytes_)
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise _NoDisponible("La respuesta local no tiene el formato esperado de SearXNG.")
        return data["results"][:30], bool(data.get("unresponsive_engines"))
    except (OSError, http.client.HTTPException, ValueError, UnicodeError) as e:
        raise _NoDisponible("No se pudo consultar SearXNG en tu equipo. Comprueba el puerto y que el servicio esté en marcha.") from e
    finally:
        conexion.close()


def buscar(nombre, direccion):
    n = _limpiar_consulta(nombre, 140)
    d = _limpiar_consulta(direccion, 210)
    if not _marca(n):
        raise ValueError("Falta el nombre público del negocio para buscar.")
    # Search by public name and the full street/number from this individual business only.
    consulta = f'"{n}"' + (f" {d}" if d else "")
    if "barcelona" not in _palabras(n + " " + d):
        consulta += " Barcelona"
    manual = "https://duckduckgo.com/?" + urlencode({"q": consulta})
    encontradas = _overture(n, d)
    puerto = _puerto()
    parcial, fallo = False, ""
    if not puerto:
        fallo = "SearXNG no está configurado. Puedes buscar a mano o instalar el buscador local."
    else:
        try:
            resultados, parcial = _searxng(puerto, consulta)
            for raw in resultados:
                if isinstance(raw, dict):
                    c = _candidata(n, d, raw.get("url"), raw.get("title"), raw.get("content"), "SearXNG")
                    if c:
                        encontradas.append(c)
        except _NoDisponible as e:
            fallo = str(e)
    candidatas = []
    vistas = set()
    cupos = {}
    for c in sorted(encontradas, key=lambda a: (_ADR_ORDEN[a["coincidencia"]], _ORDEN[a["tipo"]],
                                                a["fuente"] != "Overture importado", not a["url"].startswith("https://"))):
        p = urlsplit(c["url"])
        llave = (p.netloc.removeprefix("www."), p.path.rstrip("/"), p.query, c["coincidencia"], c["motivo"])
        # Keep contradictory locations separate even if a chain uses one shared landing page.
        cupo = (c["tipo"], c["coincidencia"])
        if llave not in vistas and cupos.get(cupo, 0) < 3:
            candidatas.append(c)
            vistas.add(llave)
            cupos[cupo] = cupos.get(cupo, 0) + 1
        if len(candidatas) >= 12:
            break
    if candidatas:
        resultado = "candidatas"
        aviso = "Son pistas: no se han visitado los enlaces ni verificado webs o reservas. Revisa la dirección antes de utilizar un enlace."
    elif fallo or parcial:
        resultado = "pendiente"
        aviso = "Comprobación pendiente; no se puede concluir que el negocio no tenga web o citas online."
    else:
        resultado = "sin_resultados"
        aviso = "No salió ningún enlace suficientemente relacionado. Esto no demuestra que el negocio no tenga web."
    if fallo:
        aviso += " " + fallo
    if parcial:
        aviso += " Algunos motores no respondieron; la búsqueda puede estar incompleta."
    return {"candidatas": candidatas, "aviso": aviso, "buscar_manual": manual, "estado": resultado}
