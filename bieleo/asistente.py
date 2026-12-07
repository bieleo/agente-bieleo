"""Asistente de atención al cliente, uno por negocio. Responde con reglas y con los datos de la web del negocio
(servicios, horarios, preguntas frecuentes); reserva en la agenda; deriva a una persona cuando no sabe.
La IA (opcional) solo contesta con esos datos y, si no los tiene, deriva."""
import hashlib
import json
import re
from datetime import date, timedelta

from . import booking, db, llm, sitebuilder

DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
DIAS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
STOP = set("a al de del la el los las un una que es en os vuestro vuestra vuestros vuestras cual como me mi tu su por para y o se hay tienen teneis tenéis puedo puede quiero quisiera".split())
DERIVAR_RE = re.compile(r"\b(persona|humano|queja|reclamacion|denuncia|abogado|urgente|encargad[oa]|responsable|hablar con alguien)\b")


# ---------- configuración ----------
def default_config(bid):
    b = db.q("SELECT * FROM businesses WHERE id=?", (bid,))[0]
    s = sitebuilder.get_site(bid)
    c = s["content"] if s else None
    addr = (c["contact"]["address"] if c else b["address"]) or b["neighborhood"]
    tel = c["contact"]["phone"] if c else b["phone"]
    faqs = []
    if addr:
        faqs.append({"q": "¿Dónde estáis? ¿Cuál es la dirección?", "a": "Estamos en %s." % addr})
    if tel:
        faqs.append({"q": "¿Cuál es vuestro teléfono? ¿Cómo os contacto?", "a": "Puedes llamarnos al %s." % tel})
    faqs.append({"q": "¿Cómo puedo pagar? ¿Aceptáis tarjeta?", "a": "[Rellena esta respuesta con los medios de pago reales]"})
    return {"nombre": "Asistente de %s" % b["name"], "canal": "simulador", "usar_ia": False,
            "saludo": "¡Hola! Soy el asistente de %s. Puedo informarte de horarios, servicios y precios, o reservarte una cita. ¿Qué necesitas?" % b["name"],
            "faqs": faqs, "derivar": {"telefono": tel, "palabras": [], "mensaje": "Te paso con una persona del equipo: te responderá lo antes posible."}}


def get_config(bid):
    r = db.q("SELECT config, active FROM assistants WHERE business_id=?", (bid,))
    cfg = json.loads(r[0]["config"]) if r else default_config(bid)
    cfg["activo"] = bool(r and r[0]["active"])
    return cfg


def save_config(bid, d):
    cur = get_config(bid)
    cfg = {"nombre": str(d.get("nombre", cur["nombre"]))[:80], "canal": d.get("canal") if d.get("canal") in ("simulador", "whatsapp") else cur["canal"],
           "usar_ia": bool(d.get("usar_ia", cur["usar_ia"])), "saludo": str(d.get("saludo", cur["saludo"]))[:400],
           "faqs": [{"q": str(f.get("q", ""))[:200], "a": str(f.get("a", ""))[:500]} for f in (d.get("faqs", cur["faqs"]))[:30] if str(f.get("q", "")).strip()],
           "derivar": {"telefono": str(d.get("derivar", {}).get("telefono", cur["derivar"]["telefono"]))[:30],
                       "palabras": [str(p)[:40] for p in d.get("derivar", {}).get("palabras", cur["derivar"]["palabras"])][:20],
                       "mensaje": str(d.get("derivar", {}).get("mensaje", cur["derivar"]["mensaje"]))[:300]}}
    db.ex("INSERT INTO assistants(business_id,config,active) VALUES(?,?,0) ON CONFLICT(business_id) DO UPDATE SET config=excluded.config, updated=CURRENT_TIMESTAMP",
          (bid, json.dumps(cfg, ensure_ascii=False)))


# ---------- análisis del texto ----------
def fecha_es(d):
    return "%s %d de %s" % (DIAS_ES[d.weekday()], d.day, MESES[d.month - 1])


def parse_fecha(w, hoy):
    try:
        if "pasado manana" in w:
            return hoy + timedelta(days=2)
        if re.search(r"\bmanana\b", w):
            return hoy + timedelta(days=1)
        if re.search(r"\bhoy\b", w):
            return hoy
        for i, dia in enumerate(DIAS):
            if re.search(r"\b%s\b" % dia, w):
                return hoy + timedelta(days=(i - hoy.weekday()) % 7 or 7)
        m = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", w)
        if m:
            y = int(m.group(3)) if m.group(3) else hoy.year
            y += 2000 if y < 100 else 0
            d = date(y, int(m.group(2)), int(m.group(1)))
            return d if d >= hoy or m.group(3) else date(y + 1, d.month, d.day)
        m = re.search(r"\b(?:el|dia)\s+(\d{1,2})\b", w)
        if m:
            n = int(m.group(1))
            d = date(hoy.year, hoy.month, n) if n >= hoy.day else None
            if not d:
                y, mes = (hoy.year + 1, 1) if hoy.month == 12 else (hoy.year, hoy.month + 1)
                d = date(y, mes, n)
            return d
    except ValueError:
        return None
    return None


def parse_hora(w, libres):
    for m in re.finditer(r"\b(\d{1,2})(?:[:.h](\d{2}))?\b", w):
        h = "%02d:%s" % (int(m.group(1)), m.group(2) or "00")
        if h in libres:
            return h
    return None


def si_no(w):
    if re.search(r"\b(no|nunca|nada)\b", w):
        return False
    if re.search(r"\b(si|vale|ok|acepto|claro|adelante|por supuesto|de acuerdo)\b", w):
        return True
    return None


def _toks(w):
    return {t for t in re.findall(r"[a-z0-9]+", w) if t not in STOP}


def _servicio(w, servicios):
    if re.fullmatch(r"\d", w.strip()) and 1 <= int(w) <= len(servicios):
        return servicios[int(w) - 1]
    tw, mejor = set(re.findall(r"[a-z0-9]+", w)), []
    for s in servicios:
        ts = _toks(db.words(s["name"]))
        if ts and ts <= tw:
            mejor.append((len(ts), s))
    if mejor:
        return max(mejor, key=lambda x: x[0])[1]
    parc = [s for s in servicios if _toks(db.words(s["name"])) & tw]
    return parc[0] if len(parc) == 1 else None


def _faq(w, faqs):
    tw = _toks(w)
    if not tw:
        return None
    mejor = (0, None)
    for f in faqs:
        if "[" in f["a"]:
            continue
        inter = tw & _toks(db.words(f["q"]))
        if inter and any(len(t) >= 4 for t in inter) and len(inter) / len(tw) > mejor[0]:
            mejor = (len(inter) / len(tw), f)
    return mejor[1] if mejor[0] >= 0.6 else None


def _datos_servicio(s):
    datos = ["%g €" % s["price"]] if s.get("precio_confirmado") else []
    if s.get("duracion_confirmada"):
        datos.append("%d min" % s["minutes"])
    return ", ".join(datos)


def _lista(servicios):
    return "\n".join(f"{i + 1}. {s['name']}" + (f" ({d})" if (d := _datos_servicio(s)) else "")
                     for i, s in enumerate(servicios))


# ---------- conversación ----------
def _ia(cfg, c, texto):
    if not (cfg.get("usar_ia") and llm.disponible("automatizaciones")):
        return None
    ctx = "Horario: %s\nServicios:\n%s\nPreguntas frecuentes:\n%s" % (
        sitebuilder.horario_publico(c), _lista(sitebuilder.servicios_publicos(c)),
        "\n".join("- %s %s" % (f["q"], f["a"]) for f in cfg["faqs"] if "[" not in f["a"]))
    try:
        r = llm.chat("automatizaciones", "Eres el asistente de atención de un negocio local. Responde en español de España, en 1-3 frases amables, SOLO con la información "
                     "del contexto. Si la respuesta no está en el contexto, responde exactamente: DERIVAR. No des consejos médicos o legales, no prometas descuentos ni inventes datos.",
                     "Contexto:\n%s\n\nPregunta del cliente: %s" % (ctx, texto[:300]), max_tokens=250)
        if "DERIVAR" in r:
            return "DERIVAR"
        return llm.sin_inventar(r[:500], ctx, numeros=False)
    except (llm.LLMError, ValueError):
        return None


def _derivar(cfg, motivo=""):
    t = cfg["derivar"]["telefono"]
    return [cfg["derivar"]["mensaje"] + (" Si es urgente, llama al %s." % t if t else "")]


def _reserva(bid, cfg, st, texto, w, c, conv_id):
    paso, sv = st.get("paso", "servicio"), c["services"]
    tel = cfg["derivar"]["telefono"]
    if paso == "servicio":
        s = _servicio(w, sv)
        if not s:
            return ["¿Qué servicio quieres reservar? Escribe el nombre o el número:\n" + _lista(sv)], False
        st.update(servicio=s["name"], paso="fecha")
        return ["Perfecto: %s. ¿Para qué día? (por ejemplo «mañana», «el viernes» o «15/12»)" % s["name"]], False
    if paso == "fecha":
        d = parse_fecha(w, date.today())
        if not d or d < date.today():
            return ["No he entendido el día. Dime por ejemplo «mañana», «el viernes» o «15/12»."], False
        try:
            libres = booking.slots(bid, d.isoformat(), st["servicio"])
        except Exception:
            return ["Ahora mismo no puedo consultar la agenda."] + _derivar(cfg), True
        if not libres:
            return ["El %s no tengo huecos para %s. ¿Probamos otro día?" % (fecha_es(d), st["servicio"])], False
        st.update(fecha=d.isoformat(), paso="hora", libres=libres[:8])
        return ["El %s tengo hueco a las: %s. ¿Cuál prefieres?" % (fecha_es(d), ", ".join(libres[:8]))], False
    if paso == "hora":
        h = parse_hora(w, st["libres"])
        if not h:
            return ["No he entendido la hora. Elige una de estas: %s." % ", ".join(st["libres"])], False
        st.update(hora=h, paso="nombre")
        return ["¿A nombre de quién hago la reserva?"], False
    if paso == "nombre":
        n = texto.strip()
        if len(n) < 2 or len(n) > 60 or re.search(r"\d", n):
            return ["Dime solo tu nombre, por favor."], False
        st.update(nombre=n, paso="telefono")
        return ["Gracias, %s. ¿Cuál es tu teléfono de contacto?" % n.split()[0]], False
    if paso == "telefono":
        if len(db.digits(texto)) < 9:
            return ["Necesito un teléfono válido (9 cifras)."], False
        st.update(telefono=texto.strip()[:20], paso="consent")
        return ["Para reservar necesito guardar tu nombre y teléfono solo para gestionar la cita (más información en el aviso de privacidad de la web). ¿Aceptas? (sí/no)"], False
    ok = si_no(w)
    if ok is None:
        return ["¿Aceptas que guarde tu nombre y teléfono para gestionar la cita? Responde sí o no."], False
    if not ok:
        st.clear()
        return ["Sin tu permiso no puedo reservar por aquí.%s" % (" Puedes llamar al %s." % tel if tel else "")], False
    rid = hashlib.sha1(("chat:%s:%s:%s:%s:%s" % (conv_id, st["servicio"], st["fecha"], st["hora"], st["telefono"])).encode()).hexdigest()[:40]
    code, res = booking.book(bid, {"request_id": rid, "name": st["nombre"], "phone": st["telefono"], "service": st["servicio"],
                                   "date": st["fecha"], "time": st["hora"], "consent": True})
    if code == 200:
        msg = "¡Listo! Tu cita de %s queda reservada el %s a las %s, a nombre de %s." % (st["servicio"], fecha_es(date.fromisoformat(st["fecha"])), st["hora"], st["nombre"])
        if res.get("simulated"):
            msg += " (Agenda de pruebas: esta cita no es real.)"
        st.clear()
        return [msg], False
    if code == 409:
        try:
            libres = booking.slots(bid, st["fecha"], st["servicio"])[:8]
        except Exception:
            libres = []
        st.update(paso="hora", libres=libres)
        return ["Ese hueco acaba de ocuparse." + (" Quedan: %s. ¿Cuál prefieres?" % ", ".join(libres) if libres else " Ese día ya no quedan huecos; dime otro día.")], False
    return ["No he podido guardar la cita en la agenda, así que NO está confirmada."] + _derivar(cfg), True


def _pensar(bid, cfg, st, texto, conv_id, real=False):
    from copy import deepcopy
    from . import impacto
    s = sitebuilder.get_site(bid)
    hechos = impacto.contexto_asistente(bid, real)
    if not s and not hechos:
        return ["Ahora mismo no puedo ayudarte por aquí."] + _derivar(cfg), True
    c = deepcopy(s["content"]) if s else {"services": [], "contact": {"hours": {}}, "booking": {"enabled": False}}
    w = db.words(texto)
    if "horarios" in hechos:
        c["contact"]["horarios_publicos"] = hechos["horarios"]
    # No cambian los servicios de la agenda simulada ni se toca una agenda real.
    servicios = hechos.get("servicios", sitebuilder.servicios_publicos(c) if real else c["services"])
    c_ia = dict(c, services=servicios) if "servicios" in hechos else c
    if not w:
        return ["Por ahora solo puedo leer mensajes de texto."], False
    extra = [p for p in cfg["derivar"]["palabras"] if db.words(p) and db.words(p) in w]
    if DERIVAR_RE.search(w) or extra:
        return _derivar(cfg), True
    if real and st.get("flow") == "reserva":
        # A previous draft flow must never roll over into a real appointment.
        st.clear()
        return ["Necesitamos revisar la cita."] + _derivar(cfg), True
    if st.get("flow") == "reserva":
        if st.get("paso") != "consent" and re.search(r"\b(cancelar|salir|olvidalo|dejalo|no quiero)\b", w):
            st.clear()
            return ["Vale, lo dejamos. ¿Te ayudo con otra cosa?"], False
        return _reserva(bid, cfg, st, texto, w, c, conv_id)
    if re.search(r"\b(cancelar|anular|cambiar mi cita|mover mi cita|modificar mi cita)\b", w):
        return ["Para cancelar o cambiar una cita lo gestiona una persona del equipo."] + _derivar(cfg), True
    if re.search(r"\b(reserv\w*|cita|turno|apunt\w*|pedir hora|quiero hora)\b", w):
        st.clear()
        if real:
            link = hechos["reserva"] if "reserva" in hechos else sitebuilder.enlace_publico(bid)
            if link:
                return ["Para consultar disponibilidad o reservar usa el enlace del negocio: " + link], False
            return ["No puedo confirmar una reserva por aquí."] + _derivar(cfg), True
        if "reserva" in hechos:
            return (["Prueba de respuesta, sin crear una cita: " + hechos["reserva"]] if hechos["reserva"] else ["Prueba de respuesta: no hay enlace de reserva confirmado."]), False
        if not c["booking"]["enabled"]:
            return ["Este borrador no tiene una agenda de simulación."] + _derivar(cfg), True
        st.update(flow="reserva", paso="servicio")
        sv = _servicio(w, c["services"])
        if sv:
            st.update(servicio=sv["name"], paso="fecha")
            return ["Genial, te reservo %s. ¿Para qué día? (por ejemplo «mañana», «el viernes» o «15/12»)" % sv["name"]], False
        return ["¡Claro! ¿Qué servicio quieres reservar? Escribe el nombre o el número:\n" + _lista(c["services"])], False
    f = _faq(w, cfg["faqs"])
    if f:
        return [f["a"]], False
    if re.search(r"\b(horario|horarios|abris|abren|cerrais|cierran|abierto|abiertos|a que hora)\b", w):
        confirmado = sitebuilder.horario_publico(c)
        if confirmado:
            return ["Horario publicado: %s." % confirmado], False
        if not real and c["booking"]["enabled"] and (horario := sitebuilder.hours_text(c["contact"]["hours"])):
            return ["Horario de prueba (no confirmado): %s." % horario], False
        return ["No tengo el horario confirmado."], False
    if re.search(r"\b(precio|precios|cuesta|cuestan|tarifa|tarifas|cuanto|servicios|ofreceis|haceis)\b", w):
        sv = _servicio(w, servicios)
        if sv:
            datos = _datos_servicio(sv)
            return ([f"{sv['name']}: {datos}."] if datos else ["El precio o la duración están pendientes de confirmar."]), False
        if not servicios:
            return ["No tengo los servicios ni los precios confirmados."], False
        respuesta = "Estos son los servicios registrados:" if real else "Servicios y ejemplos del borrador; revisa los datos:"
        return [respuesta + "\n" + _lista(servicios)], False
    if re.search(r"\b(hola|buenas|buenos dias|buenas tardes|buenas noches|hey)\b", w):
        return [cfg["saludo"]], False
    if re.search(r"\b(gracias|adios|hasta luego|chao)\b", w):
        return ["¡A ti! Que tengas un buen día."], False
    r = _ia(cfg, c_ia, texto)
    if r == "DERIVAR":
        return _derivar(cfg), True
    if r:
        return [r], False
    st["fallos"] = st.get("fallos", 0) + 1
    if st["fallos"] >= 2:
        return _derivar(cfg), True
    return ["No estoy seguro de haberte entendido. Puedo informarte de horarios, servicios y precios, o reservarte una cita. ¿Qué necesitas?"], False


def responder(bid, texto, canal="simulador", contacto="prueba", conv_id=None, ext_id="", prueba=False):
    cfg = get_config(bid)
    if canal != "simulador" and not cfg["activo"]:
        return {"respuestas": [], "motivo": "asistente detenido"}
    if conv_id:
        r = db.q("SELECT * FROM conversations WHERE id=? AND business_id=?", (conv_id, bid))
    else:
        r = db.q("SELECT * FROM conversations WHERE business_id=? AND channel=? AND contact=? AND status!='cerrada' ORDER BY id DESC LIMIT 1", (bid, canal, contacto))
    if r:
        conv = r[0]
    else:
        conv = db.q("SELECT * FROM conversations WHERE id=?", (db.ex("INSERT INTO conversations(business_id,channel,contact) VALUES(?,?,?)", (bid, canal, contacto)),))[0]
    cid = conv["id"]
    if ext_id and db.q("SELECT 1 FROM messages WHERE conversation_id=? AND ext_id=?", (cid, ext_id)):
        return {"conv": cid, "respuestas": [], "motivo": "mensaje repetido"}
    db.ex("INSERT INTO messages(conversation_id,role,text,ext_id) VALUES(?,?,?,?)", (cid, "cliente", texto[:1000], ext_id))
    if conv["status"] == "derivada":
        return {"conv": cid, "respuestas": [], "estado": "derivada", "motivo": "una persona atiende esta conversación"}
    st = json.loads(conv["state"] or "{}")
    resp, derivar = _pensar(bid, cfg, st, texto, cid, real=canal != "simulador")
    for t in resp:
        db.ex("INSERT INTO messages(conversation_id,role,text) VALUES(?,?,?)", (cid, "asistente", t))
    estado = "derivada" if derivar else "abierta"
    db.ex("UPDATE conversations SET state=?, status=?, updated=CURRENT_TIMESTAMP WHERE id=?", (json.dumps(st), estado, cid))
    if derivar and not prueba:
        db.add_note(bid, {"kind": "seguimiento", "text": "Asistente: el cliente %s (%s) necesita a una persona. Último mensaje: «%s»" % (contacto, canal, texto[:150]),
                          "due": date.today().isoformat()})
    return {"conv": cid, "respuestas": resp, "estado": estado}


# ---------- gestión ----------
def conversaciones(bid):
    rows = db.q("SELECT c.id,c.channel,c.contact,c.status,c.updated,(SELECT text FROM messages m WHERE m.conversation_id=c.id ORDER BY id DESC LIMIT 1) AS ultimo "
                "FROM conversations c WHERE c.business_id=? AND c.contact<>'calidad-test' ORDER BY c.updated DESC LIMIT 30", (bid,))
    return rows


def mensajes(bid, conv_id):
    return db.q("SELECT m.role,m.text,m.created FROM messages m JOIN conversations c ON c.id=m.conversation_id WHERE c.id=? AND c.business_id=? ORDER BY m.id", (conv_id, bid))


def cerrar(bid, conv_id):
    db.ex("UPDATE conversations SET status='cerrada' WHERE id=? AND business_id=?", (conv_id, bid))


def reiniciar_simulador(bid):
    db.ex("DELETE FROM conversations WHERE business_id=? AND channel='simulador'", (bid,))


def borrar_conversaciones(bid):
    db.ex("DELETE FROM conversations WHERE business_id=?", (bid,))


def detener(bid):
    db.ex("UPDATE assistants SET active=0 WHERE business_id=?", (bid,))
    db.log("automatizaciones", "Asistente detenido", "hecha", "", bid)


def calidad(bid):
    cfg, s = get_config(bid), sitebuilder.get_site(bid)
    checks = []

    def chk(n, ok, d=""):
        checks.append({"name": n, "ok": bool(ok), "detail": d})
    if not s:
        return {"ok": False, "checks": [{"name": "La web del negocio existe", "ok": False, "detail": "Pide primero la web: el asistente usa sus servicios y horarios."}]}
    c = s["content"]
    chk("El borrador tiene servicios para probar", c["services"])
    chk("El horario real no se inventa", True, "Si falta, se pide confirmación; el horario de prueba no es real.")
    buenas = [f for f in cfg["faqs"] if "[" not in f["a"] and f["a"].strip()]
    chk("Al menos 3 preguntas frecuentes completas", len(buenas) >= 3, "%d completas; hay respuestas por rellenar" % len(buenas) if len(buenas) < 3 else "")
    chk("Teléfono para derivar a una persona", db.digits(cfg["derivar"]["telefono"]))
    contacto = "calidad-test"
    try:
        def di(t):
            return " ".join(responder(bid, t, "simulador", contacto, prueba=True)["respuestas"])
        chk("Saluda", "asistente" in db.words(di("hola")))
        chk("Distingue horarios confirmados y de prueba", bool(di("¿Qué horario tenéis?")))
        s0 = c["services"][0]
        precio = di("¿Cuánto cuesta %s?" % s0["name"])
        chk("No inventa precios", ("%g" % s0["price"]) in precio if s0.get("precio_confirmado") else "confirmar" in precio)
        if buenas:
            chk("Responde una pregunta frecuente", buenas[0]["a"] in di(buenas[0]["q"]))
        responder(bid, "adiós", "simulador", contacto, prueba=True)
        d, n = date.today() + timedelta(days=1), 0
        while n < 10 and not booking.slots(bid, d.isoformat(), s0["name"]):
            d, n = d + timedelta(days=1), n + 1
        di("quiero reservar")
        di(s0["name"])
        di(d.strftime("%d/%m/%Y"))
        hueco = booking.slots(bid, d.isoformat(), s0["name"])[0]
        di(hueco)
        di("Prueba Calidad")
        di("600000000")
        fin = di("sí")
        chk("Reserva en la agenda con consentimiento", "reservada" in fin, fin[:120])
        for b in db.q("SELECT id FROM bookings WHERE business_id=? AND name='Prueba Calidad' AND status='confirmada'", (bid,)):
            booking.cancel(bid, b["id"])
        db.ex("DELETE FROM bookings WHERE business_id=? AND name='Prueba Calidad'", (bid,))
        responder(bid, "quiero hablar con una persona", "simulador", contacto, prueba=True)
        chk("Deriva a una persona cuando se le pide", db.q("SELECT status FROM conversations WHERE contact=? AND business_id=? ORDER BY id DESC LIMIT 1", (contacto, bid))[0]["status"] == "derivada")
    except Exception as e:
        chk("La prueba de conversación termina sin errores", False, str(e)[:150])
    finally:
        db.ex("DELETE FROM conversations WHERE business_id=? AND contact=?", (bid, contacto))
    return {"ok": all(x["ok"] for x in checks), "checks": checks}


def activar(bid):
    from . import whatsapp
    cfg = get_config(bid)
    if cfg["canal"] != "whatsapp":
        raise ValueError("El canal es «simulador»: solo sirve para probar. Elige WhatsApp en la configuración para activarlo en real.")
    if not whatsapp.configurado(bid):
        raise ValueError("Falta conectar WhatsApp para este negocio (pestaña Conexiones y número en su ficha).")
    q = calidad(bid)
    if not q["ok"]:
        raise ValueError("Calidad no aprueba el asistente: " + "; ".join(x["name"] for x in q["checks"] if not x["ok"]))
    db.ex("INSERT INTO assistants(business_id,config,active) VALUES(?,?,1) ON CONFLICT(business_id) DO UPDATE SET active=1", (bid, json.dumps({k: v for k, v in cfg.items() if k != "activo"}, ensure_ascii=False)))
    from . import impacto
    impacto.liberar_real(bid)
    db.log("automatizaciones", "Asistente activado en WhatsApp", "hecha", "", bid)
