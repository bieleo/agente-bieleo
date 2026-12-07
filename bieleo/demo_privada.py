"""Borrador comercial local separado de la web y de la agenda del negocio."""

import base64
import json
from html import escape
from string import Template
from urllib.parse import urlsplit

from . import completar, db, images, pipeline_web, presentacion_web

SCHEMA = """CREATE TABLE IF NOT EXISTS demos_privadas(
    business_id INTEGER PRIMARY KEY REFERENCES businesses(id) ON DELETE CASCADE,
    data TEXT NOT NULL
);"""
CAMPOS = ("titulo", "subtitulo", "servicios", "enlace_reserva", "boton")


def _limpiar(value, limit):
    return " ".join(str(value or "").split())[:limit]


def _servicios(value):
    rows = value if isinstance(value, list) else str(value or "").splitlines()
    return list(dict.fromkeys(_limpiar(line, 180) for line in rows[:20] if isinstance(line, str) and _limpiar(line, 180)))


def _negocio(bid):
    rows = db.q("SELECT name,activity,address,phone,neighborhood FROM businesses WHERE id=?", (bid,))
    if not rows:
        raise LookupError("Negocio no encontrado.")
    return rows[0]


def _url_reserva(ficha):
    if ficha.get("estado_reserva") not in {"online", "enlace_visible"}:
        return ""
    link = completar.url_publica(ficha.get("reserva"))
    host = urlsplit(link).hostname or ""
    if not host or host.endswith((".localhost", ".local", ".internal", ".invalid", ".onion")):
        return ""
    return link


def leer(bid):
    rows = db.q("SELECT data FROM demos_privadas WHERE business_id=?", (bid,))
    if not rows:
        return {}
    borrador = json.loads(rows[0]["data"])
    vigente = _url_reserva(completar.leer(bid))
    if borrador.get("enlace_reserva") and borrador["enlace_reserva"] != vigente:
        borrador["enlace_reserva"] = ""
    return borrador


def preparar(bid):
    """Genera una sola vez; preservar las ediciones al volver a abrir."""
    with db.LOCK:
        negocio = _negocio(bid)
        anterior = leer(bid)
        if anterior:
            return anterior
        ficha = completar.leer(bid)
        _, etiqueta, _, _ = pipeline_web.perfil_sector(negocio["activity"])
        d = {
            "titulo": _limpiar(negocio["name"], 110),
            "subtitulo": (f"{etiqueta} en {negocio['neighborhood']}." if negocio["neighborhood"]
                          else f"{etiqueta}. Consulta los servicios y la información de contacto."),
            "servicios": _servicios(ficha.get("servicios", [])) if completar.fuente_verificada(ficha) else [],
            "enlace_reserva": _url_reserva(ficha),
            "boton": "Ver agenda del negocio",
        }
        db.ex("INSERT OR IGNORE INTO demos_privadas(business_id,data) VALUES(?,?)",
              (bid, json.dumps(d, ensure_ascii=False)))
        return leer(bid)


def guardar(bid, cambios):
    if not isinstance(cambios, dict):
        raise ValueError("Los cambios de la demo no son válidos.")
    with db.LOCK:
        actual = leer(bid)
        if not actual:
            raise LookupError("Prepara la demo antes de editarla.")
        d = {campo: cambios.get(campo, actual.get(campo)) for campo in CAMPOS}
        d["titulo"] = _limpiar(d["titulo"], 110)
        d["subtitulo"] = _limpiar(d["subtitulo"], 300)
        d["servicios"] = _servicios(d["servicios"])
        d["boton"] = _limpiar(d["boton"], 70) or "Ver agenda del negocio"
        valor = str(d.get("enlace_reserva") or "").strip()
        d["enlace_reserva"] = completar.url_publica(valor)
        if not d["titulo"]:
            raise ValueError("La demo necesita un título.")
        if valor and (not d["enlace_reserva"] or d["enlace_reserva"] != _url_reserva(completar.leer(bid))):
            raise ValueError("Para cambiar la agenda, verifica primero el enlace en Completar ficha.")
        db.ex("UPDATE demos_privadas SET data=? WHERE business_id=?", (json.dumps(d, ensure_ascii=False), bid))
        return d


HTML = Template("""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>$titulo · Demo privada</title>
<style>:root{--p:$color;--soft:$soft}$css</style></head>
<body><aside class="export-draft">Demo privada · No publicada</aside>
<div class="top wrap"><span class="brand">$titulo</span><nav aria-label="Navegación">
<a class="nav-link" href="#servicios">Servicios</a><a class="nav-link" href="#galeria">Galería</a><a class="nav-link" href="#contacto">Contacto</a></nav></div>
<main class="wrap">
<header class="hero"><div class="copy"><p class="kicker">$sector</p><h1>$titulo</h1><p class="lede">$subtitulo</p>
<div class="actions">$reserva<a class="btn alt" href="#servicios">Ver servicios</a></div></div>$visual</header>
<section class="panel" id="servicios"><p class="kicker">Qué puedes consultar</p><h2>$servicios_titulo</h2>$servicios</section>
<section class="panel" id="galeria"><p class="kicker">Imágenes</p><h2>Galería</h2>$aviso<div class="gal">$galeria</div></section>
<section class="panel" id="contacto"><div class="band"><p class="kicker">Visita y contacto</p><h2>Información práctica</h2>$contacto</div></section>
</main><footer class="foot wrap">Borrador de presentación para revisión. No crea citas ni confirma disponibilidad.</footer>
</body></html>""")


def _presentacion_fotos(bid, sector, color):
    """Only images belonging to this business or local, labelled editorial illustrations."""
    mime = {".jpeg": "jpeg", ".jpg": "jpeg", ".png": "png", ".webp": "webp"}
    media = []
    restantes = 12_000_000  # Bound the standalone HTML size, even if many photos are uploaded.
    for path in images.fotos_autorizadas(bid):
        try:
            if path.stat().st_size > min(restantes, 8_000_000):
                continue
            with path.open("rb") as f:
                contenido = f.read(min(restantes, 8_000_000) + 1)
            if not contenido or len(contenido) > min(restantes, 8_000_000):
                continue
        except OSError:
            continue
        restantes -= len(contenido)
        data = base64.b64encode(contenido).decode("ascii")
        media.append({"image": path.name, "embedded": f"data:image/{mime[path.suffix.lower()]};base64,{data}",
                      "caption": "Foto del negocio", "credit": "Foto autorizada del negocio"})
        if len(media) == 4:
            return media

    sheet = ""
    if sector == "peluqueria":
        try:
            raw = images.BANCO_PELUQUERIA.read_bytes()
            if 0 < len(raw) <= 1_500_000:
                sheet = "data:image/webp;base64," + base64.b64encode(raw).decode("ascii")
        except OSError:
            pass
    for i in range(len(media), 4):
        if sheet:
            media.append({"image": "peluqueria-editorial.webp", "tile": i, "embedded": sheet,
                          "caption": images.FOTOS_PELUQUERIA[i], "illustrative": True})
        else:
            label, svg = images.svg_sector(sector, color, i)
            embedded = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode("ascii")
            media.append({"image": "ilustracion.svg", "embedded": embedded, "caption": label,
                          "illustrative": True})
    return media


def render(bid):
    d = leer(bid)
    if not d:
        return ""
    negocio = _negocio(bid)
    sector, etiqueta, _, _ = pipeline_web.perfil_sector(negocio["activity"])
    _, color, soft, ejemplos = presentacion_web.perfil(sector)
    reserva = ""
    if d["enlace_reserva"]:
        reserva = '<a class="btn" href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (
            escape(d["enlace_reserva"], quote=True), escape(d["boton"]),
        )
    elif negocio.get("phone") and (digitos := db.digits(negocio["phone"])):
        tel = ("+" if negocio["phone"].strip().startswith("+") else "") + digitos
        reserva = '<a class="btn" href="tel:%s">Llamar</a>' % escape(tel)
    servicios_titulo = "Servicios" if d["servicios"] else "Propuesta de servicios"
    items = "".join("<li>%s</li>" % escape(line) for line in d["servicios"])
    if not items:
        items = "".join("<li><strong>%s</strong><small>Idea por confirmar</small></li>" % escape(line)
                        for line in ejemplos)
    contacto = []
    if negocio.get("address"):
        contacto.append("<li><strong>Dirección</strong>%s</li>" % escape(negocio["address"]))
    if negocio.get("phone"):
        contacto.append("<li><strong>Teléfono</strong>%s</li>" % escape(negocio["phone"]))
    if horas := pipeline_web.ficha_util(bid).get("horarios"):
        contacto.append("<li><strong>Horario publicado</strong>%s</li>" % escape(" · ".join(horas)))
    portada, *fotos = _presentacion_fotos(bid, sector, color)
    aviso = ('<p class="editorial-note">Las imágenes marcadas como ilustrativas son de referencia y no muestran el local.</p>'
             if any(x.get("illustrative") for x in [portada, *fotos]) else "")
    if portada.get("illustrative"):
        portada["credit"] = "No muestra el local"
    galeria = "".join('<figure>%s<figcaption>%s%s</figcaption></figure>' % (
        presentacion_web.imagen(foto, "", etiqueta), escape(foto["caption"]),
        ' <span class="tag">Imagen ilustrativa</span>' if foto.get("illustrative") else "") for foto in fotos)
    return HTML.substitute(titulo=escape(d["titulo"]), subtitulo=escape(d["subtitulo"]),
                           sector=escape(etiqueta), color=color, soft=soft, css=presentacion_web.CSS,
                           visual=presentacion_web.portada(portada, "", etiqueta), reserva=reserva,
                           servicios_titulo=servicios_titulo, servicios='<ul class="cards">' + items + '</ul>',
                           aviso=aviso, galeria=galeria,
                           contacto='<ul class="facts">' + "".join(contacto) + '</ul>' if contacto
                           else '<p>La dirección, el horario y el teléfono están pendientes de confirmar.</p>')
