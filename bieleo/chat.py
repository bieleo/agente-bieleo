"""Chat con los agentes. El Coordinador entiende órdenes en español (con reglas, y con IA si la asignas) y las ejecuta repartiendo el trabajo;
cada agente atiende las órdenes de su especialidad. Todo lo que hace es interno: nunca envía, publica ni gasta nada por su cuenta."""
import json
import re

from . import (agents, asistente, barrios, contratos, db, diagnostico, herramientas, learn, llm, publicidad, radar, video)
from .sectores import detectar_actividad

COORD = "coordinador"
FORMATOS_PALABRAS = [("story", ["stor", "historia", "reel", "tiktok", "estado"]), ("instagram_vertical", ["vertical", "4:5"]), ("facebook", ["facebook", "horizontal"]),
                     ("cartel_a4", ["a4", "imprimir", "impreso"]), ("instagram_post", ["instagram", "cuadrado", "post"])]


def nombre(agente):
    return "Coordinador" if agente == COORD else agents.AG[agente]["name"]


class Ctx:
    def __init__(self, agente, texto, bid=None):
        self.agente, self.texto, self.bid_ctx, self.w = agente, texto, bid, db.words(texto)
        self.ov = {}

    def actividad(self):
        if self.ov.get("actividad"):
            return self.ov["actividad"]
        return detectar_actividad(self.texto)

    def zona(self):
        """Devuelve (zona, mencionada). zona '' = toda Barcelona."""
        w = self.ov.get("zona_w") or self.w
        if re.search(r"\b(toda barcelona|en barcelona|la ciudad|toda la ciudad)\b", w):
            return "", True
        mejor = None
        for dist, lista in barrios.DISTRITOS.items():
            for b in lista:
                n = db.words(barrios._ART.sub("", b.split(",")[0].split(" i ")[0].strip()))
                if len(n) >= 4 and re.search(r"\b%s\b" % re.escape(n), w) and (not mejor or len(n) > mejor[0]):
                    mejor = (len(n), b)
        if mejor:
            return mejor[1], True
        for dist in barrios.DISTRITOS:
            if db.words(dist) in w:
                return barrios.PREFIJO_DISTRITO + dist, True
        return None, False

    def negocio(self):
        """Devuelve (bid, None) o (None, respuesta_de_aclaración)."""
        w = self.ov.get("negocio_w") or self.w
        if self.bid_ctx and not self.ov.get("negocio_w") and re.search(r"\b(este|esta|ese|esa|aqui|actual)\b", w):
            return self.bid_ctx, None
        rows = db.q("SELECT id,name FROM businesses")
        hit = [(len(db.words(r["name"])), r) for r in rows if db.words(r["name"]) and db.words(r["name"]) in w]
        if hit:
            m = max(x[0] for x in hit)
            ganadores = [r for l, r in hit if l == m]
            if len(ganadores) == 1:
                return ganadores[0]["id"], None
        else:
            toks = lambda s: {t for t in re.findall(r"[a-z0-9]+", s) if len(t) >= 4 and t not in {"pelu", "peluqueria", "restaurante", "bar"}}
            tw = set(re.findall(r"[a-z0-9]+", w))
            ganadores = [r for r in rows if toks(db.words(r["name"])) and toks(db.words(r["name"])) <= tw]
            if len(ganadores) == 1:
                return ganadores[0]["id"], None
        if not ganadores and self.bid_ctx:
            return self.bid_ctx, None
        cand = ganadores or rows[-6:]
        if not cand:
            return None, R("Todavía no hay negocios en el CRM. Búscalos en el radar o añádelos a mano.")
        return None, R("¿De qué negocio hablas?" if not ganadores else "Hay varios negocios con ese nombre. ¿Cuál?", opciones=[x["name"] for x in cand[:6]], ejemplo=self.texto)


def R(texto, enlaces=None, opciones=None, ejemplo=None):
    """Respuesta. Las opciones son botones que reenvían la orden con el nombre elegido."""
    o = [{"texto": x, "enviar": "%s (%s)" % (ejemplo, x) if ejemplo else x} for x in (opciones or [])]
    return {"respuesta": texto, "enlaces": enlaces or [], "opciones": o}


def L(texto, vista, id=None, **extra):
    return dict({"texto": texto, "vista": vista, "id": id}, **extra)


def _num(w, *claves):
    for k in claves:
        m = re.search(r"\b(?:%s)\s*(?:de|a|:)?\s*(\d+(?:[.,]\d+)?)" % k, w)
        if m:
            return m.group(1).replace(",", ".")
    return ""


# ---------- acciones ----------
def a_ayuda(c):
    perm = [x for x in ACCIONES if (c.agente == COORD or x["agente"] in (c.agente, "*")) and x.get("ejemplo")]
    t = "Soy %s. Puedes pedirme, por ejemplo:\n" % nombre(c.agente) + "\n".join("• " + x["ejemplo"] for x in perm)
    if c.agente != COORD:
        a = agents.AG[c.agente]
        t += "\n\nMi trabajo: %s" % a["job"]
        if a["tools"]:
            t += "\nMis herramientas: " + "; ".join(x["nombre"] for x in a["tools"]) + "."
    return R(t)


def a_resumen(c):
    r = herramientas.resumen()
    seg = "\n".join("• %s %s: %s" % (s["due"], s["business"], s["text"]) for s in r["seguimientos"][:5]) or "• Nada pendiente."
    return R("Negocios: %d · Webs hechas: %d · Reservas: %d · Aprendizajes por revisar: %d.\nSeguimientos:\n%s" % (r["negocios"], r["webs_hechas"], r["reservas"], r["aprendizajes_pendientes"], seg),
             [L("Abrir la Oficina", "oficina")])


def a_lista(c):
    rows = db.list_businesses()
    if not rows:
        return R("No hay negocios en el CRM todavía.", [L("Abrir el radar", "radar")])
    return R("Tienes %d negocios:\n%s" % (len(rows), "\n".join("• %s (%s, %s)" % (b["name"], b["stage"], b["activity"] or "sin actividad") for b in rows[:12])), [L("Abrir Negocios", "negocios")])


def a_buscar(c):
    act = c.actividad()
    zona, ment = c.zona()
    if not act:
        return R("¿Qué actividad busco? Por ejemplo: peluquerías, restaurantes, gimnasios, dentistas…", opciones=["Busca peluquerías" + (" en " + (zona or "Barcelona") if ment else "")])
    if not ment:
        return R("¿En qué barrio? Dime uno (por ejemplo Gràcia, el Raval, Sants) o «toda Barcelona».", opciones=["Busca %s en Gràcia" % act.lower(), "Busca %s en toda Barcelona" % act.lower()])
    try:
        r = radar.search(zona, act, ("osm", "overture"))
    except radar.RadarError as e:
        return R("No he podido buscar: %s" % e)
    top = "\n".join("• %s — %s, web: %s" % (x["name"], x["phone"] or "sin teléfono", x["web_status"].replace("_", " ")) for x in r["resultados"][:5])
    av = ("\n" + " ".join(r["avisos"])) if r["avisos"] else ""
    return R("He encontrado %d negocios de %s en %s (fuentes: %s).\n%s%s\nNada de esto se guarda hasta que tú lo decidas." % (len(r["resultados"]), act.lower(), zona or "toda Barcelona", ", ".join(r["fuentes"]) or "ninguna", top or "• (sin resultados)", av),
             [L("Ver en el radar (mapa y fichas)", "radar", zona=zona, act=act)])


def _con_negocio(f):
    def g(c):
        bid, pregunta = c.negocio()
        return pregunta if pregunta else f(c, bid, db.q("SELECT name FROM businesses WHERE id=?", (bid,))[0]["name"])
    return g


@_con_negocio
def a_crear_web(c, bid, n):
    agents.request_web(bid)
    return R("Encargo en marcha: la web de %s pasa por CRM → Imágenes → Webs → Interfaz y Legal → Calidad. Si algo falla, guardo lo hecho y podrás reanudar." % n, [L("Seguirlo en su ficha", "ficha", bid)])


@_con_negocio
def a_estado(c, bid, n):
    r = agents.runs(bid)
    if not r["tasks"]:
        return R("Todavía no hay ningún encargo para %s. Puedo crear su web si me lo pides." % n, [L("Abrir su ficha", "ficha", bid)])
    return R("Estado del último encargo de %s:\n%s" % (n, "\n".join("• %s: %s%s" % (t["title"], t["status"].replace("_", " "), (" — " + t["error"]) if t["error"] else "") for t in r["tasks"])), [L("Abrir su ficha", "ficha", bid)])


@_con_negocio
def a_reanudar(c, bid, n):
    r = agents.runs(bid)
    if not r["run_id"]:
        return R("No hay ningún encargo de %s que reanudar." % n)
    agents.resume(r["run_id"])
    return R("Reanudo el encargo de %s: solo se repite lo que falló o quedó pendiente." % n, [L("Seguirlo en su ficha", "ficha", bid)])


@_con_negocio
def a_propuesta(c, bid, n):
    t = herramientas.preparar_propuesta(bid)["texto"]
    return R("Borrador de propuesta para %s (no se envía nada; queda como nota con un seguimiento a 7 días):\n\n%s" % (n, t[:700] + ("…" if len(t) > 700 else "")), [L("Abrir su ficha", "ficha", bid)])


@_con_negocio
def a_contrato(c, bid, n):
    p = {"precio": _num(c.w, "precio", "por", "cuesta"), "mantenimiento": _num(c.w, "mantenimiento"), "plazo_dias": _num(c.w, "plazo"), "duracion_meses": _num(c.w, "duracion")}
    nombre_f, _ = contratos.generar(bid, {k: v for k, v in p.items() if v})
    falta = "" if contratos.proveedor().get("nombre") else "\nAviso: faltan tus datos como proveedor (Conexiones → Mis datos) y salen en amarillo."
    return R("Contrato en borrador para %s generado (%s). Los campos pendientes salen en amarillo. Es orientativo: revísalo con un abogado.%s" % (n, nombre_f, falta),
             [{"texto": "Descargar el contrato (.docx)", "url": "/api/businesses/%d/contrato/%s" % (bid, nombre_f)}, L("Abrir su ficha", "ficha", bid)])


@_con_negocio
def a_legal(c, bid, n):
    r = herramientas.revisar_contacto(bid)
    return R("Antes de contactar con %s:\n%s\n%s" % (n, "\n".join("• %s: %s" % (p["tema"], p["detalle"]) for p in r["puntos"]), r["nota"]))


@_con_negocio
def a_diagnostico(c, bid, n):
    r = diagnostico.diagnosticar(bid)
    if not r["ok"]:
        return R(r["error"], [L("Abrir su ficha", "ficha", bid)])
    return R("Diagnóstico de la web de %s (%s):\n%s\nMejoras detectadas: %d. Comercial las usará en la propuesta." % (n, r["nota"], "\n".join("• [%s] %s: %s" % (h["estado"], h["tema"], h["detalle"]) for h in r["hallazgos"]), r["mejoras"]), [L("Abrir su ficha", "ficha", bid)])


@_con_negocio
def a_comprobar_web(c, bid, n):
    r = radar.check_web(bid)
    return R("%s: %s" % (n, r["mensaje"]), [{"texto": "Buscar a mano en internet", "url": r["buscar"]}, L("Abrir su ficha", "ficha", bid)])


def _formato(c, defecto):
    return next((f for f, ps in FORMATOS_PALABRAS if any(p in c.w for p in ps)), defecto)


@_con_negocio
def a_cartel(c, bid, n):
    f = _formato(c, "instagram_post")
    cid = publicidad.crear(bid, f)
    return R("Cartel creado para %s en formato «%s». Puedes cambiar marca, textos, imagen y formato y exportarlo en SVG o PNG. No se publica nada." % (n, publicidad.FORMATOS[f][0]),
             [L("Abrir el cartel", "ficha", bid, creatividad=cid)])


@_con_negocio
def a_video(c, bid, n):
    f = _formato(c, "story")
    f = f if f in video.FORMATOS else "story"
    vid = video.crear(bid, f)
    return R("Vídeo corto creado para %s (%s, %.0f s, sin música). Edita las escenas, míralo y grábalo desde el navegador. No se publica nada." % (n, publicidad.FORMATOS[f][0], video.info(vid)["total"]),
             [L("Abrir el vídeo", "ficha", bid, creatividad=vid)])


@_con_negocio
def a_asistente_probar(c, bid, n):
    r = asistente.calidad(bid)
    return R("Calidad del asistente de %s: %s\n%s" % (n, "APROBADO" if r["ok"] else "NO aprobado", "\n".join("%s %s %s" % ("✔" if x["ok"] else "✘", x["name"], x["detail"]) for x in r["checks"])), [L("Abrir su ficha", "ficha", bid)])


@_con_negocio
def a_asistente_detener(c, bid, n):
    asistente.detener(bid)
    return R("Asistente de %s detenido: deja de responder en los canales reales." % n, [L("Abrir su ficha", "ficha", bid)])


@_con_negocio
def a_asistente_activar(c, bid, n):
    return R("Activar el asistente en WhatsApp lo haces tú desde su ficha: Calidad lo comprueba antes y Meta puede cobrar los mensajes, así que no lo hago por orden de chat.", [L("Abrir su ficha", "ficha", bid)])


def a_copia(c):
    return R("Copia de seguridad lista (contiene datos de clientes: guárdala en un sitio seguro).", [{"texto": "Descargar copia", "url": "/api/backup"}])


def a_aprendizajes(c):
    n = db.q("SELECT COUNT(*) n FROM learnings WHERE status='propuesta'")[0]["n"]
    return R("Hay %d aprendizajes propuestos por los agentes esperando tu revisión. Solo se usa lo que apruebas." % n, [L("Revisar aprendizajes", "aprendizajes")])


def a_recordar(c):
    m = re.match(r"^\s*(?:recuerda|apunta|anota|ten en cuenta|a partir de ahora)\s*(?:que|:)?\s*(.+)", c.texto, re.I | re.S)
    if not m:
        return R("¿Qué quieres que recuerde?")
    ag = c.agente
    previo = llm.instrucciones(ag)
    llm.set_instrucciones(ag, (previo + "\n" if previo else "") + "- " + m.group(1).strip()[:300])
    return R("Anotado en las instrucciones de %s. Puedes verlas y editarlas en su pantalla." % nombre(ag), [L("Abrir su pantalla", "agente", ag)])


def a_abrir(c):
    w = c.w
    for clave, vista in (("radar", "radar"), ("conexion", "conexiones"), ("aprendizaje", "aprendizajes"), ("oficina", "oficina"), ("negocios", "negocios")):
        if clave in w:
            return R("Abriendo %s." % clave, [L("Abrir " + clave, vista)])
    for k, a in agents.AG.items():
        if db.words(a["name"]) in w or k in w:
            return R("Abriendo la pantalla de %s." % a["name"], [L("Abrir " + a["name"], "agente", k)])
    bid, pregunta = c.negocio()
    return pregunta if pregunta else R("Abriendo su ficha.", [L("Abrir ficha", "ficha", bid)])


def a_ocho_b(c):
    return R("8B prepara un borrador genérico. Elige el sector y confirma en su herramienta; no envío nada desde el chat.",
             [L("Abrir 8B", "agente", "webs", herramienta="8b")])


def a_openverse(c):
    return R("Openverse busca fotos con licencia y autor. Abre la herramienta y busca por el tema de la foto.",
             [L("Abrir Openverse", "agente", "imagenes", herramienta="openverse")])


def a_ffmpeg(c):
    return R("FFmpeg edita clips locales. Elige el archivo y la operación; el original no se modifica.",
             [L("Abrir FFmpeg", "agente", "video", herramienta="ffmpeg")])


# (id, dueño, patrón sobre texto normalizado, ejemplo, función) — el orden importa
def _acc(i, ag, pat, ej, fn):
    return {"id": i, "agente": ag, "re": re.compile(pat), "ejemplo": ej, "fn": fn}


V = r"(?:crea\w*|haz|hacer|monta\w*|prepara\w*|genera\w*|construye|quiero|necesito|pide|dame)"
ACCIONES = [
    _acc("recordar", "*", r"^\s*(recuerda|apunta|anota|ten en cuenta|a partir de ahora)\b", "Recuerda que los carteles deben ser en tonos cálidos", a_recordar),
    _acc("herramienta_8b", "webs", r"\b8b\b", "Abre 8B", a_ocho_b),
    _acc("herramienta_openverse", "*", r"\bopenverse\b", "Abre Openverse", a_openverse),
    _acc("herramienta_ffmpeg", "video", r"\bffmpeg\b", "Abre FFmpeg", a_ffmpeg),
    _acc("asistente_activar", "automatizaciones", r"\b(activa\w*|enciende|pon en marcha)\b.*\basistente\b", None, a_asistente_activar),
    _acc("asistente_detener", "automatizaciones", r"\b(deten\w*|para|parar|apaga\w*)\b.*\basistente\b", "Detén el asistente de Pelu Marta", a_asistente_detener),
    _acc("asistente_probar", "automatizaciones", r"\basistente\b.*\b(prueba|probar|comprueba|calidad|revisa)\b|\b(prueba|comprueba|revisa)\b.*\basistente\b", "Prueba el asistente de Pelu Marta", a_asistente_probar),
    _acc("copia", "plataforma", r"\bcopia de seguridad\b|\bbackup\b", "Haz una copia de seguridad", a_copia),
    _acc("contrato", "contratos", r"\bcontrato\b", "Haz el contrato de Pelu Marta, precio 600 y mantenimiento 30", a_contrato),
    _acc("video", "video", r"\b(video|videos|reel|clip)\b", "Haz un vídeo para Instagram de Pelu Marta", a_video),
    _acc("cartel", "publicidad", r"\b(cartel|carteles|anuncio|creatividad|flyer|post|publicidad)\b", "Haz un cartel para stories de Pelu Marta", a_cartel),
    _acc("comprobar_web", "buscador", r"\b(comprueba|comprobar)\b.*\b(web|pagina)\b", "Comprueba la web de Pelu Marta", a_comprobar_web),
    _acc("diagnostico", "buscador", r"\b(diagnostic\w*|analiza (su|la) web|revisa (su|la) web)\b", "Diagnostica la web de Pelu Marta", a_diagnostico),
    _acc("legal", "legal", r"\b(legal|rgpd|lssi|robinson|puedo contactar|puedo llamar)\b", "¿Puedo contactar con Pelu Marta? Revisa lo legal", a_legal),
    _acc("propuesta", "comercial", r"\b(propuesta|presupuesto)\b", "Prepara la propuesta para Pelu Marta", a_propuesta),
    _acc("crear_web", "webs", r"\b%s\b.*\b(web|pagina)\b|\b(web|pagina)\b.*\b(para|de)\b" % V, "Crea la web de Pelu Marta", a_crear_web),
    _acc("reanudar", "coordinador", r"\b(reanuda\w*|reintenta\w*|continua\w*|sigue con)\b", "Reanuda lo de Pelu Marta", a_reanudar),
    _acc("resumen", "analista", r"\b(resumen|como va todo|que hay pendiente|pendientes|estado general|seguimientos)\b", "Dame un resumen de cómo va todo", a_resumen),
    _acc("estado", "coordinador", r"\b(como va|como van|que tal va|estado de|en que punto)\b", "¿Cómo va lo de Pelu Marta?", a_estado),
    _acc("aprendizajes", "coordinador", r"\b(aprendizajes?|has aprendido)\b", "¿Qué aprendizajes hay pendientes?", a_aprendizajes),
    _acc("lista", "crm", r"\b(que negocios|mis negocios|lista de negocios|negocios tengo|cuantos negocios)\b", "¿Qué negocios tengo?", a_lista),
    _acc("buscar", "buscador", r"\b(busca\w*|encuentra|localiza|rastrea)\b", "Busca peluquerías en Gràcia", a_buscar),
    _acc("abrir", "*", r"\b(abre|abrir|ve a|ir a|llevame|muestrame|enseñame)\b", "Abre el radar · Abre la pantalla de Comercial", a_abrir),
    _acc("ayuda", "*", r"\b(ayuda|que puedes hacer|que sabes hacer|que haces|comandos|para que sirves)\b", "Ayuda", a_ayuda),
]
POR_ID = {a["id"]: a for a in ACCIONES}


def _interpretar_llm(c):
    """Con IA asignada: elige la acción y rellena los datos; el resultado se valida antes de ejecutarse."""
    perm = [a for a in ACCIONES if a["ejemplo"] and (c.agente == COORD or a["agente"] in (c.agente, "*"))]
    cat = "\n".join("- %s: %s" % (a["id"], a["ejemplo"]) for a in perm)
    sistema = ("Eres %s en una oficina de agentes para negocios de Barcelona. Elige UNA acción del catálogo que cumpla la orden del usuario, o «ninguna». "
               "Responde SOLO con JSON: {\"accion\":\"id|ninguna\",\"negocio\":\"nombre mencionado o vacío\",\"zona\":\"barrio mencionado o vacío\",\"actividad\":\"actividad mencionada o vacía\","
               "\"respuesta\":\"si accion es ninguna, una respuesta breve y útil\"}.\nCatálogo:\n%s" % (nombre(c.agente), cat))
    try:
        txt = llm.chat(c.agente, sistema, c.texto[:400], max_tokens=300)
        m = re.search(r"\{.*\}", txt, re.S)
        d = json.loads(m.group(0))
    except (llm.LLMError, ValueError, AttributeError):
        return None
    ids = {a["id"] for a in perm}
    acc = d.get("accion")
    if acc in ids:
        if d.get("negocio"):
            c.ov["negocio_w"] = db.words(str(d["negocio"]))
        if d.get("zona"):
            c.ov["zona_w"] = db.words(str(d["zona"]))
        if d.get("actividad"):
            c.ov["actividad"] = detectar_actividad(str(d["actividad"]))
        return POR_ID[acc]["fn"](c)
    resp = str(d.get("respuesta") or "")[:400]
    try:
        return R(llm.sin_inventar(resp, c.texto)) if resp else None
    except ValueError:
        return None


def _charla_ia(c):
    if c.agente == COORD or not llm.disponible(c.agente):
        return None
    a = agents.AG[c.agente]
    hechos = "%s %s %s" % (a["job"], " ".join(x["nombre"] + " " + x["descripcion"] for x in a["tools"]), c.texto)
    try:
        t = llm.chat(c.agente, "Eres %s, agente de una oficina digital para negocios locales de Barcelona. Tu trabajo: %s Responde en español, breve (máx 4 frases), "
                     "sobre tu trabajo y herramientas. No inventes datos de clientes, cifras ni promesas. Si te piden algo que no es tuyo, dilo." % (a["name"], a["job"]), c.texto[:400], max_tokens=250)
        return R(llm.sin_inventar(t[:600], hechos))
    except (llm.LLMError, ValueError):
        return None


def hablar(agente, texto, bid=None):
    if agente != COORD and agente not in agents.AG:
        raise ValueError("Agente desconocido.")
    texto = str(texto or "").strip()[:600]
    if not texto:
        raise ValueError("Escribe una orden.")
    c = Ctx(agente, texto, bid)
    db.ex("INSERT INTO chat_msgs(agent,role,text) VALUES(?,?,?)", (agente, "usuario", texto))
    r = None
    for a in ACCIONES:
        if a["re"].search(c.w):
            if agente != COORD and a["agente"] not in (agente, "*"):
                dueño = a["agente"]
                r = R("Eso lo hace %s. Pídeselo al Coordinador o ábrele su pantalla." % nombre(dueño), [L("Abrir " + nombre(dueño), "agente", dueño), L("Hablar con el Coordinador", "agente", COORD)])
            else:
                try:
                    r = a["fn"](c)
                except Exception as e:
                    r = R("No he podido hacerlo: %s" % e)
            break
    if r is None:
        r = _interpretar_llm(c) if llm.disponible(agente) else None
    if r is None:
        r = _charla_ia(c)
    if r is None:
        r = R("No he entendido la orden. Escribe «ayuda» para ver lo que sé hacer.%s" % ("" if llm.disponible(agente) else " (Si asignas una IA a este agente, entenderé órdenes escritas con más libertad.)"))
    db.ex("INSERT INTO chat_msgs(agent,role,text) VALUES(?,?,?)", (agente, "agente", r["respuesta"]))
    return r


def historial(agente, n=40):
    return list(reversed(db.q("SELECT role,text,created FROM chat_msgs WHERE agent=? ORDER BY id DESC LIMIT ?", (agente, n))))


def limpiar(agente):
    db.ex("DELETE FROM chat_msgs WHERE agent=?", (agente,))
