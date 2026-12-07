"""Herramientas de los agentes (fase 2): Comercial, Legal, Interfaz, Analista y Plataforma."""
import io
import re
import sqlite3
import zipfile
from datetime import date, timedelta

from . import db, diagnostico, engines, llm, pipeline_web, sitebuilder


# ---------- Interfaz ----------
def _lum(h):
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(h1, h2="#ffffff"):
    a, b = sorted((_lum(h1), _lum(h2)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def revisar_interfaz(bid):
    c = sitebuilder.get_site(bid)["content"]
    page = sitebuilder.render(bid, c, "/media/%d/" % bid)
    ratio = contrast(c["brand"]["primary"])
    checks = [
        {"name": "Vista móvil (viewport)", "ok": 'name="viewport"' in page, "detail": ""},
        {"name": "Todas las imágenes tienen texto alternativo", "ok": all('alt="' in t for t in re.findall(r"<img[^>]*>", page)), "detail": ""},
        {"name": "Cada campo del formulario tiene etiqueta", "ok": page.count("<label") >= len(re.findall(r"<input|<select", page)), "detail": ""},
        {"name": "Botones legibles (contraste con texto blanco ≥ 3)", "ok": ratio >= 3, "detail": "contraste %.1f" % ratio},
    ]
    avisos = ["El contraste del color principal (%.1f) es justo; para texto pequeño se recomienda 4.5 o más." % ratio] if 3 <= ratio < 4.5 else []
    if not all(x["ok"] for x in checks):
        raise RuntimeError("Interfaz: " + "; ".join(x["name"] for x in checks if not x["ok"]))
    return {"checks": checks, "avisos": avisos}


# ---------- Legal ----------
NOTA_LEGAL = "Orientativo: no es asesoramiento legal. Revísalo con un profesional antes de publicar o contactar."


def revisar_legal_web(bid):
    c = sitebuilder.get_site(bid)["content"]
    lg = c["legal"]
    checks = [
        {"name": "Texto de privacidad incluido", "ok": bool(lg["texto"].strip()), "detail": ""},
        {"name": "Casilla de consentimiento en la reserva", "ok": c["booking"]["enabled"], "detail": "obligatoria para reservar"},
    ]
    avisos = [NOTA_LEGAL]
    if not lg["nif"].strip():
        avisos.append("Falta el NIF/CIF del titular: complétalo en «Titular legal» antes de publicar la web.")
    return {"checks": checks, "avisos": avisos}


def revisar_contacto(bid):
    b = db.q("SELECT * FROM businesses WHERE id=?", (bid,))[0]
    puntos = [
        ("Origen del dato", "Guarda de dónde sacaste los datos (ya consta en «Fuente»). Al primer contacto debes poder decir al negocio de dónde los obtuviste."),
        ("Fotos y logos", "Usa solo fotos que el negocio te haya autorizado; las ilustraciones y de banco se muestran como ilustrativas."),
    ]
    if b["email"]:
        puntos.append(("Email comercial", "Un primer email comercial sin relación previa ni consentimiento puede incumplir la LSSI. Mejor un primer contacto por teléfono o en persona."))
    if b["phone"]:
        puntos.append(("Llamada o WhatsApp", "Para llamadas comerciales comprueba la lista Robinson; los mensajes comerciales por WhatsApp requieren consentimiento previo."))
    puntos.append(("Qué NO hace la app", "No envía mensajes ni publica nada sin tu orden."))
    db.log("legal", "Revisión de contacto", "hecha", b["name"], bid)
    return {"puntos": [{"tema": t, "detalle": d} for t, d in puntos], "nota": NOTA_LEGAL}


# ---------- Comercial ----------
def preparar_propuesta(bid):
    b = db.q("SELECT * FROM businesses WHERE id=?", (bid,))[0]
    s = sitebuilder.get_site(bid)
    ficha = pipeline_web.ficha_util(bid)
    tiene_agenda = bool(sitebuilder.enlace_publico(bid))
    web = ficha.get("web") if ficha.get("estado_web") == "localizada" else ""
    if not web and ficha.get("estado_web") != "no_localizada" and b["web_status"] == "encontrada":
        web = b["web_url"]
    if tiene_agenda:
        gancho = "Ya tenéis un enlace de reserva online. Puedo proponeros cómo integrarlo en la web sin cambiar vuestro sistema."
    elif web:
        gancho = "He visto vuestra web (%s) y me gustaría enseñaros opciones para facilitar las reservas." % web
    elif ficha.get("estado_web") == "no_localizada" or b["web_status"] == "no_encontrada":
        gancho = "No he encontrado una web propia de %s y me gustaría proponeros una sencilla, con reservas online." % b["name"]
    else:
        gancho = "Os escribo porque os quiero proponer una web con reservas online para %s." % b["name"]
    d = diagnostico.ultimo(bid)
    if d and d.get("ok"):
        mejoras = [x["detalle"] for x in d["hallazgos"] if x["estado"] == "mejora"][:3]
        if mejoras:
            gancho += " Al ver vuestra página principal he notado: " + " ".join(mejoras)
    ia_usada = False
    if llm.disponible("comercial"):
        hechos = "%s. Actividad: %s. Zona: %s. %s" % (b["name"], b["activity"], b["neighborhood"] or "Barcelona", gancho)
        try:
            t = llm.chat("comercial", "Redactas el primer párrafo de un mensaje comercial breve en español de España, cercano y respetuoso, para proponer una web con reservas online a un negocio local. "
                         "Máximo 70 palabras. Usa SOLO los datos dados, sin inventar cifras, premios ni promesas, y sin saludo ni despedida.", hechos, max_tokens=200)
            gancho, ia_usada = llm.sin_inventar(t, hechos), True
        except (llm.LLMError, ValueError):
            pass
    servicios = ""
    reales = ficha.get("servicios") or ([x["name"] for x in sitebuilder.servicios_publicos(s["content"])] if s else [])
    if reales:
        servicios = "\nLa propuesta se basa en los servicios que constan en vuestra ficha: %s. Podemos revisarlos juntos.\n" % "; ".join(reales[:3])
    elif s:
        servicios = "\nHe preparado un borrador de diseño. Aún faltan vuestros servicios reales.\n"
    prestacion = "integración de vuestro enlace de citas" if tiene_agenda else "opciones de reserva a confirmar"
    texto = ("BORRADOR%s – revisa y personaliza antes de enviar (la app no envía nada)\n\nAsunto: Reservas online para %s\n\nHola, soy [tu nombre].\n%s%s\n"
             "Propuesta: web adaptada a móvil, %s y mantenimiento. Precio: [a acordar].\n¿Os va bien que os la enseñe esta semana?\n\n[Tu nombre] · [teléfono]" % (" (párrafo redactado con IA)" if ia_usada else "", b["name"], gancho, servicios, prestacion))
    db.add_note(bid, {"kind": "propuesta", "text": texto})
    db.add_note(bid, {"kind": "seguimiento", "text": "Preguntar si han visto la propuesta", "due": (date.today() + timedelta(days=7)).isoformat()})
    db.log("comercial", "Borrador de propuesta", "hecha", b["name"], bid)
    return {"texto": texto}


# ---------- Analista ----------
def resumen():
    hoy = date.today().isoformat()
    cnt = lambda sql, a=(): db.q(sql, a)[0]["n"]
    seg = db.q("SELECT n.id,n.text,n.due,n.business_id,b.name AS business FROM notes n JOIN businesses b ON b.id=n.business_id "
               "WHERE n.kind='seguimiento' AND n.done=0 AND n.due<>'' AND n.due<=? ORDER BY n.due", ((date.today() + timedelta(days=7)).isoformat(),))
    return {
        "negocios": cnt("SELECT COUNT(*) n FROM businesses"),
        "por_etapa": {r["stage"]: r["n"] for r in db.q("SELECT stage, COUNT(*) n FROM businesses GROUP BY stage")},
        "por_web": {r["web_status"]: r["n"] for r in db.q("SELECT web_status, COUNT(*) n FROM businesses GROUP BY web_status")},
        "webs_hechas": cnt("SELECT COUNT(*) n FROM sites"),
        "reservas": cnt("SELECT COUNT(*) n FROM bookings WHERE status='confirmada'"),
        "aprendizajes_pendientes": cnt("SELECT COUNT(*) n FROM learnings WHERE status='propuesta'"),
        "seguimientos": [dict(s, vencido=s["due"] < hoy) for s in seg],
    }


# ---------- Plataforma ----------
def conexiones():
    from . import gcal, whatsapp
    return engines.check_all() + [{"name": "Agenda de reservas", "uso": "citas", "ok": True, "opcional": False, "coste": "gratis",
                                   "detail": "Cada negocio usa agenda simulada o su calendario privado de Google (según lo que elijas en su ficha)."},
        {"name": "Google Calendar", "uso": "citas reales", "ok": gcal.estado()["conectado"], "opcional": True, "coste": "gratis",
         "detail": "Conectado." if gcal.estado()["conectado"] else "Sin conectar: las reservas usan la agenda simulada."},
        {"name": "WhatsApp", "uso": "asistente de atención", "ok": whatsapp.estado()["token"] and whatsapp.estado()["app_secret"], "opcional": True,
         "coste": "de pago según volumen", "detail": "Configurado." if whatsapp.estado()["token"] else "Sin configurar: el asistente solo funciona en el simulador."}]


def copia_seguridad():
    tmp = db.DATA / "_copia.db"
    with db.LOCK:
        src, dst = db._c(), sqlite3.connect(tmp)
        src.backup(dst)
        dst.close()
        src.close()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(tmp, "bieleo.db")
        for p in (db.DATA / "media").rglob("*"):
            if p.is_file():
                z.write(p, "media/" + p.relative_to(db.DATA / "media").as_posix())
    tmp.unlink()
    db.log("plataforma", "Copia de seguridad", "hecha")
    return buf.getvalue()
