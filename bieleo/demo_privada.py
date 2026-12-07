"""Borrador comercial local separado de la web y de la agenda del negocio."""

import json
from html import escape
from string import Template
from urllib.parse import urlsplit

from . import completar, db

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
    rows = db.q("SELECT name FROM businesses WHERE id=?", (bid,))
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
        d = {
            "titulo": _limpiar(negocio["name"], 110),
            "subtitulo": "Descubre el negocio y sus servicios.",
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
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>$titulo · Demo privada</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f8f2e8;color:#182d2a;font:1rem/1.6 system-ui,sans-serif}
main{width:min(70rem,100%);margin:auto;padding:clamp(1rem,5vw,4rem)}
.hero{border-radius:1.75rem;background:#18453c;color:#fff4d8;padding:clamp(1.35rem,6vw,4.2rem);position:relative;overflow:hidden}
.hero:after{content:'';position:absolute;inset:auto -12rem -14rem auto;width:32rem;height:32rem;border:2rem solid #2d6658;border-radius:50%;pointer-events:none}
.hero>*{position:relative;z-index:1}
.tag{display:inline-block;background:#ffe1a3;color:#4a3511;font-weight:700;font-size:.81rem;padding:.32rem .75rem;border-radius:5rem;letter-spacing:.03em}
h1,h2{font-family:Georgia,serif;line-height:1.07;overflow-wrap:anywhere}
h1{font-size:clamp(2.2rem,7vw,5.25rem);max-width:14ch;margin:1.1rem 0 .7rem}
h2{font-size:clamp(1.6rem,4vw,2.4rem);margin:.2rem 0 1rem}
.hero p{margin:0 0 1rem;max-width:48ch;color:#fff4d8}
a{display:inline-block;padding:.65rem 1rem;color:#134236;background:#fff2cf;border-radius:.6rem;font-weight:750;text-decoration:underline;text-underline-offset:.2em}
a:focus-visible{outline:3px solid #f5ca72;outline-offset:3px}
section.servicios{padding:clamp(1rem,4vw,3rem) 0}
ul{list-style:none;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,14rem),1fr));gap:.75rem}
li{background:#fffaf0;border:1px solid #dfcfb4;border-radius:.85rem;padding:1rem;overflow-wrap:anywhere}
footer{color:#4b5752;font-size:.86rem;padding:1rem 0;border-top:1px solid #dfcfb4}
</style></head>
<body><main>
<header class="hero"><span class="tag">Demo privada · No publicada</span>
<h1>$titulo</h1><p>$subtitulo</p>$reserva</header>
$servicios
<footer>Borrador de presentación para revisión. No crea citas ni confirma disponibilidad.</footer>
</main></body></html>""")


def render(bid):
    d = leer(bid)
    if not d:
        return ""
    booking = ""
    if d["enlace_reserva"]:
        booking = '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (
            escape(d["enlace_reserva"], quote=True), escape(d["boton"]),
        )
    servicios = ""
    if d["servicios"]:
        items = "".join("<li>%s</li>" % escape(line) for line in d["servicios"])
        servicios = '<section class="servicios" aria-labelledby="servicios"><h2 id="servicios">Servicios</h2><ul>%s</ul></section>' % items
    return HTML.substitute(titulo=escape(d["titulo"]), subtitulo=escape(d["subtitulo"]), reserva=booking, servicios=servicios)
