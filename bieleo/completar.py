"""Revisión de una web pública a petición del usuario. No descarga marketplaces."""
import http.client
import ipaddress
import json
import re
import socket
import ssl
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from . import db

AGENT = "AgenteBieleo"
PARTNERS = {
    "Booksy": ("booksy.com",), "Fresha": ("fresha.com",), "Treatwell": ("treatwell.es", "treatwell.com"),
    "TheFork": ("thefork.es", "thefork.com"), "Doctoralia": ("doctoralia.es",), "Playtomic": ("playtomic.com", "playtomic.io"),
    "HazUnaReserva": ("hazunareserva.com",),
    "CoverManager": ("covermanager.com",), "Calendly": ("calendly.com",), "Reservio": ("reservio.com",),
}
SOCIAL = ("instagram.com", "facebook.com", "tiktok.com", "wa.me", "whatsapp.com", "google.com", "maps.app.goo.gl")


def url_publica(v):
    v = str(v or "").strip()
    if not v or len(v) > 1600 or re.search(r"[\\\s\x00-\x1f\x7f]", v):
        return ""
    if "://" not in v:
        v = "https://" + v
    try:
        p = urlsplit(v)
        h = p.hostname or ""
        if p.scheme not in ("http", "https") or p.username or p.password or p.port not in (None, 443 if p.scheme == "https" else 80):
            return ""
        h = h.encode("idna").decode("ascii").lower().rstrip(".")
        if "." not in h or not re.fullmatch(r"[a-z0-9.-]+", h) or not re.search(r"[a-z]", h.rsplit(".", 1)[-1]):
            return ""
        return urlunsplit((p.scheme, h, p.path or "/", p.query, ""))
    except (ValueError, UnicodeError):
        return ""


def _in(host, domains):
    return any(host == d or host.endswith("." + d) for d in domains)


def proveedor(url):
    host = urlsplit(url).hostname or ""
    return next((n for n, domains in PARTNERS.items() if _in(host, domains)), "")


def _google_maps(url):
    p = urlsplit(url)
    host = p.hostname or ""
    if host in {"maps.app.goo.gl", "g.page"} or (host == "goo.gl" and p.path.startswith("/maps")):
        return True
    google = re.fullmatch(r"(?:(?:maps|www)\.)?google\.(?:com|[a-z]{2}|com\.[a-z]{2}|co\.[a-z]{2})", host)
    return bool(google and (host.startswith("maps.") or p.path == "/maps" or p.path.startswith("/maps/")))


def _externa(url):
    return _google_maps(url) or proveedor(url) or _in(urlsplit(url).hostname or "", SOCIAL)


def _peticion(url, limite, timeout=5):
    u = urlsplit(url)
    puerto = 443 if u.scheme == "https" else 80
    # Verifica todas las IP de la resolución y conecta solo a una de esas IP ya comprobadas.
    ips = {a[4][0] for a in socket.getaddrinfo(u.hostname, puerto, type=socket.SOCK_STREAM)}
    if not ips or any(not ipaddress.ip_address(i).is_global or ipaddress.ip_address(i).is_multicast for i in ips):
        raise ValueError("Solo se pueden consultar servidores públicos.")
    ctx = ssl.create_default_context()
    conn = http.client.HTTPConnection(u.hostname, puerto, timeout=timeout)
    try:
        for i in sorted(ips, key=lambda x: ":" in x):
            try:
                conn.sock = socket.create_connection((i, puerto), timeout=timeout)
                break
            except OSError:
                continue
        if not conn.sock:
            raise OSError("No se pudo conectar.")
        if u.scheme == "https":
            conn.sock = ctx.wrap_socket(conn.sock, server_hostname=u.hostname)
        path = (u.path or "/") + ("?" + u.query if u.query else "")
        conn.request("GET", path, headers={"User-Agent": AGENT, "Accept": "text/html,text/plain"})
        r = conn.getresponse()
        kind, dest = r.getheader("Content-Type", ""), r.getheader("Location", "")
        body = r.read(limite + 1) if r.status == 200 else b""
        if len(body) > limite:
            raise ValueError("Página demasiado grande para una revisión puntual.")
        return r.status, kind, dest, body.decode("utf-8", "replace")
    finally:
        conn.close()


def descargar(url):
    url = url_publica(url)
    if not url or _externa(url):
        raise ValueError("Introduce la web propia del negocio, no una plataforma de reservas o red social.")
    origin = (urlsplit(url).hostname or "").removeprefix("www.")
    checked = {}
    for _ in range(4):
        u = urlsplit(url)
        if u.hostname.removeprefix("www.") != origin or _externa(url):
            raise ValueError("La web redirige a otro dominio. Abre esa dirección y confírmala manualmente.")
        root = u.scheme + "://" + u.netloc
        if root not in checked:
            status, _, dest, body = _peticion(root + "/robots.txt", 160_000)
            if status in (301, 302, 307, 308):
                target = url_publica(urljoin(root, dest))
                t = urlsplit(target)
                if (t.hostname or "").removeprefix("www.") != origin or t.path != "/robots.txt":
                    raise ValueError("No se pudo comprobar el permiso de lectura automática de esa web.")
                status, _, _, body = _peticion(target, 160_000)
            if status not in (200, 404, 410):
                raise ValueError("No se pudo comprobar el permiso de lectura automática de esa web.")
            rp = RobotFileParser()
            rp.parse(body.splitlines())
            checked[root] = rp
        if not checked[root].can_fetch(AGENT, url):
            raise ValueError("La web no permite esta consulta automática.")
        status, kind, dest, body = _peticion(url, 850_000)
        if status in (301, 302, 303, 307, 308):
            url = url_publica(urljoin(url, dest))
            if url:
                continue
        if status != 200 or "html" not in kind.lower():
            raise ValueError("No se pudo leer una página HTML pública (%s)." % status)
        return url, body
    raise ValueError("Demasiadas redirecciones.")


class Pagina(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.scripts, self.links = [], []
        self.js, self.a = None, None

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == "script" and str(d.get("type")).lower().split(";")[0] == "application/ld+json":
            self.js = []
        if tag == "a" and d.get("href"):
            self.a = [d["href"], d.get("aria-label") or "", d.get("title") or ""]

    def handle_data(self, data):
        if self.js is not None:
            self.js.append(data)
        if self.a is not None:
            self.a.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.js is not None:
            self.scripts.append("".join(self.js))
            self.js = None
        if tag == "a" and self.a is not None:
            self.links.append((self.a[0], " ".join(self.a[1:])))
            self.a = None


def _linea(value, n=180):
    return " ".join(str(value or "").split())[:n] if isinstance(value, (str, int, float)) else ""


def _valores(value):
    return value if isinstance(value, list) else [value]


def analizar(url, html):
    doc = Pagina()
    doc.feed(html)
    result = {"web": url, "fuente": url, "fecha": date.today().isoformat(), "servicios": [], "horarios": [], "estado_web": "localizada",
              "reserva": "", "proveedor": "", "estado_reserva": "no_localizada"}
    booking = []
    for ref, texto in doc.links:
        if not str(ref).startswith(("https://", "http://", "/")) or ref.startswith(("#", "//")):
            continue
        link = url_publica(urljoin(url, ref))
        if not link:
            continue
        prov = proveedor(link)
        cita = bool(re.search(r"reserv|demana cita|pedir cita|book (?:now|online)|agenda(?:r| tu cita)|pide cita", texto, re.I))
        if cita and (prov or (urlsplit(link).hostname == urlsplit(url).hostname and link != url)):
            booking.append((link, prov or "Web propia"))
    def catalogo(node):
        for v in _valores(node):
            if not isinstance(v, dict):
                continue
            if "OfferCatalog" in _valores(v.get("@type")):
                catalogo(v.get("itemListElement"))
                continue
            item = v.get("itemOffered") or v
            if not isinstance(item, dict):
                continue
            name = _linea(item.get("name") or item.get("serviceType"), 130)
            price = _linea(v.get("price"), 40)
            currency = _linea(v.get("priceCurrency"), 6)
            if name:
                s = name + (" · " + (price + " " + currency).strip() if price and currency else "")
                if s not in result["servicios"]:
                    result["servicios"].append(s)
    for script in doc.scripts[:25]:
        try:
            root = json.loads(script)
        except (ValueError, RecursionError):
            continue
        stack = list(_valores(root))
        for _ in range(95):
            if not stack:
                break
            v = stack.pop(0)
            if not isinstance(v, dict):
                continue
            stack.extend(_valores(v.get("@graph")))
            for k in ("hasOfferCatalog", "makesOffer"):
                catalogo(v.get(k))
            if "Service" in _valores(v.get("@type")):
                catalogo(v.get("offers") or v)
            for h in _valores(v.get("openingHours")):
                line = _linea(h)
                if line and line not in result["horarios"]:
                    result["horarios"].append(line)
            for h in _valores(v.get("openingHoursSpecification")):
                if isinstance(h, dict):
                    days = ", ".join(_linea(d).rsplit("/", 1)[-1] for d in _valores(h.get("dayOfWeek")))
                    start, end = _linea(h.get("opens")), _linea(h.get("closes"))
                    if days and start and end:
                        result["horarios"].append(f"{days}: {start}–{end}")
    result["servicios"] = result["servicios"][:20]
    result["horarios"] = list(dict.fromkeys(result["horarios"]))[:12]
    if booking:
        result["reserva"], result["proveedor"] = booking[0]
        result["estado_reserva"] = "enlace_visible"
    return result


def revisar(url):
    try:
        final, html = descargar(url)
        return analizar(final, html)
    except (OSError, ValueError, http.client.HTTPException, RecursionError) as e:
        msg = str(e) if isinstance(e, ValueError) else "No se pudo cargar la web pública."
        return {"error": msg + " Puedes completar la ficha a mano."}


def leer(bid):
    rows = db.q("SELECT data FROM ficha_publica WHERE business_id=?", (bid,))
    return json.loads(rows[0]["data"]) if rows else {}


def fuente_verificada(ficha):
    """Provenance is required before reusing operational facts in a draft."""
    if not ficha.get("fecha"):
        return False
    if ficha.get("tipo_fuente") == "negocio":
        return ficha.get("confirmar_fuente_negocio") is True
    url = url_publica(ficha.get("fuente"))
    return bool(url and not _google_maps(url))


def guardar(bid, d):
    status = str(d.get("estado_reserva", "sin_revisar"))
    if status not in ("sin_revisar", "enlace_visible", "online", "solo_telefono", "no_localizada"):
        raise ValueError("Estado de reservas no válido.")
    r = {k: url_publica(d.get(k)) for k in ("web", "reserva", "fuente")}
    tipo = d.get("tipo_fuente") or "web_publica"
    if tipo not in ("web_publica", "negocio"):
        raise ValueError("Selecciona web revisada o datos facilitados por el negocio.")
    if tipo == "negocio":
        if d.get("confirmar_fuente_negocio") is not True:
            raise ValueError("Confirma que el negocio ha facilitado estos datos.")
        r.update(fuente="", fuente_etiqueta="Datos facilitados por el negocio", confirmar_fuente_negocio=True)
    else:
        if not r["fuente"] or _google_maps(r["fuente"]):
            raise ValueError("Indica la web revisada. Un enlace de Google Maps solo identifica la sucursal, no es la fuente de estos datos.")
        r["fuente_etiqueta"] = "Web revisada"
    r["tipo_fuente"] = tipo
    if (d.get("web") and (not r["web"] or _externa(r["web"]))) or (d.get("reserva") and (not r["reserva"] or _google_maps(r["reserva"]))):
        raise ValueError("Comprueba los enlaces. La web propia no puede ser una ficha de plataforma y Google Maps no es el enlace de reservas.")
    estado_web = str(d.get("estado_web") or ("localizada" if r["web"] else "sin_revisar"))
    if estado_web not in ("sin_revisar", "localizada", "no_localizada") or (estado_web == "localizada" and not r["web"]) or (estado_web == "no_localizada" and r["web"]):
        raise ValueError("Revisa el estado de la web: «localizada» necesita un enlace; «no localizada» no debe llevarlo.")
    if status in ("online", "enlace_visible") and not r["reserva"]:
        raise ValueError("Añade el enlace para marcarlo como localizado.")
    r.update(estado_web=estado_web, estado_reserva=status, proveedor=proveedor(r["reserva"]), fecha=date.today().isoformat())
    for k in ("servicios", "horarios"):
        r[k] = [line for x in str(d.get(k) or "").splitlines()[:20] if (line := _linea(x))]
    from . import impacto
    impacto.guardar_ficha(bid, r)
    return r
