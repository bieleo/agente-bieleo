"""Diagnóstico de la web actual de un negocio. Solo afirma lo que se ve en la página principal; si no se puede cargar, no concluye nada."""
import json
import re
import urllib.request
from datetime import date

from . import db

UA = "AgenteBieleo/0.3 (diagnostico de una pagina publica)"
PLATAFORMAS = {"Booksy": "booksy", "Treatwell": "treatwell", "Fresha": "fresha", "Calendly": "calendly", "SimplyBook": "simplybook", "Setmore": "setmore",
               "Bookeo": "bookeo", "Reservio": "reservio", "TheFork": "thefork", "CoverManager": "covermanager", "Cal.com": "cal.com", "Doctoralia": "doctoralia"}


def descargar(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.geturl(), r.status, r.read(600000).decode("utf-8", "replace")


def analizar(url_final, html):
    h, low = [], html.lower()

    def add(tema, estado, detalle):
        h.append({"tema": tema, "estado": estado, "detalle": detalle})
    add("Conexión segura (HTTPS)", "ok" if url_final.startswith("https://") else "mejora", "La dirección usa HTTPS." if url_final.startswith("https://") else "La web carga sin HTTPS: los navegadores la marcan como «no segura».")
    movil = 'name="viewport"' in low or "name='viewport'" in low
    add("Adaptada a móvil", "ok" if movil else "mejora", "Declara vista móvil." if movil else "No declara vista móvil (viewport): probablemente se ve mal en el teléfono.")
    plats = [n for n, k in PLATAFORMAS.items() if k in low]
    palabras = re.search(r"reserva(r| online)|pedir cita|cita previa|book (now|online)", low)
    if plats or palabras:
        add("Reservas online", "ok", "En la página principal se ve: %s." % (", ".join(plats) or "enlace o botón de reserva"))
    else:
        add("Reservas online", "mejora", "En la página principal no se ve reserva online (no se ha revisado el resto del sitio).")
    wa = re.search(r"wa\.me|api\.whatsapp\.com|whatsapp", low)
    add("WhatsApp", "ok" if wa else "info", "Hay enlace a WhatsApp." if wa else "No se ve enlace a WhatsApp en la página principal.")
    tel = 'href="tel:' in low or "href='tel:" in low
    add("Teléfono pulsable", "ok" if tel else "mejora", "El teléfono se puede pulsar." if tel else "No se ve un teléfono pulsable (tel:) en la página principal.")
    redes = [n for n, k in (("Instagram", "instagram.com"), ("Facebook", "facebook.com"), ("TikTok", "tiktok.com")) if k in low]
    add("Redes sociales", "info", "Enlaza a: %s." % ", ".join(redes) if redes else "No se ven enlaces a redes en la página principal.")
    cms = next((n for n, k in (("WordPress", "wp-content"), ("Wix", "wixstatic"), ("Squarespace", "squarespace"), ("Shopify", "cdn.shopify"), ("Jimdo", "jimdo")) if k in low), "")
    if cms:
        add("Tecnología", "info", "Parece hecha con %s." % cms)
    m = re.findall(r"(?:©|&copy;|copyright)[^0-9]{0,20}((?:19|20)\d\d)", low)
    if m:
        y = max(int(x) for x in m)
        add("Actualización", "mejora" if y < date.today().year - 2 else "ok", "El pie de página indica © %d%s." % (y, ": puede estar sin actualizar" if y < date.today().year - 2 else ""))
    return h


def diagnosticar(bid):
    b = db.q("SELECT name, web_url FROM businesses WHERE id=?", (bid,))[0]
    if not b["web_url"]:
        return {"ok": False, "error": "No hay una web guardada para este negocio."}
    url = b["web_url"] if b["web_url"].startswith("http") else "https://" + b["web_url"]
    try:
        final, status, html = descargar(url)
        if status >= 400:
            raise OSError("error %d" % status)
    except Exception as e:
        r = {"ok": False, "error": "No se pudo cargar la página (%s). No saco conclusiones sobre ella." % type(e).__name__}
        db.log("buscador", "Diagnóstico web", "fallida", r["error"], bid)
        return r
    hall = analizar(final, html)
    r = {"ok": True, "url": final, "hallazgos": hall, "mejoras": sum(1 for x in hall if x["estado"] == "mejora"),
         "nota": "Solo se ha revisado la página principal."}
    db.ex("INSERT INTO diagnosticos(business_id,data) VALUES(?,?)", (bid, json.dumps(r, ensure_ascii=False)))
    db.log("buscador", "Diagnóstico web", "hecha", "%d mejoras" % r["mejoras"], bid)
    return r


def ultimo(bid):
    r = db.q("SELECT data FROM diagnosticos WHERE business_id=? ORDER BY id DESC LIMIT 1", (bid,))
    return json.loads(r[0]["data"]) if r else None
