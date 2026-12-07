"""Agente Webs: contenido editable de la web (JSON), versiones, render HTML y exportación."""
import copy
from contextlib import closing
import hashlib
import html
import io
import json
import re
import zipfile

from . import completar, db, learn, llm, pipeline_web, presentacion_web

EXPORT_SCHEMA = """
CREATE TABLE IF NOT EXISTS site_export_reviews(
    business_id INTEGER PRIMARY KEY REFERENCES sites(business_id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    fingerprint TEXT NOT NULL,
    modo_reserva TEXT NOT NULL,
    enlace_reserva TEXT NOT NULL
);
"""

DAYS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]


def default_content(b, imgs, ficha=None):
    f = ficha or {}
    sector, etiqueta, color, ejemplos = pipeline_web.perfil_sector(b["activity"])
    zona = b["neighborhood"] or ""
    im = {i["slot"]: i for i in imgs if i.get("slot") in ("portada", "g1", "g2", "g3")}
    servicio_real = f.get("servicios") or []
    demo = sector == "peluqueria" and not servicio_real

    def pic(slot):
        i = im.get(slot, {})
        return {"image": i.get("file", ""), "illustrative": bool(i.get("illustrative")),
                "credit": i.get("credit", ""), "caption": i.get("caption", "")}

    base = "Información de servicios y contacto."
    if b["activity"]:
        base = f"{etiqueta} en {zona}." if zona else f"{etiqueta}. Conoce el negocio y su información de contacto."
    return {
        "sector": sector,
        "brand": {"primary": color},
        "hero": dict(headline=b["name"], sub=base, **pic("portada")),
        "services": [
            {"name": nombre, "price": 0, "minutes": (60, 30, 90, 30)[i % 4] if demo else 30,
             "estado": "registrado" if servicio_real else "ejemplo", "precio_confirmado": False,
             "duracion_confirmada": False}
            for i, nombre in enumerate(servicio_real or ejemplos)
        ],
        "gallery": [pic(slot) for slot in ("g1", "g2", "g3") if slot in im],
        "contact": {"phone": b["phone"], "address": b["address"], "horarios_publicos": f.get("horarios") or [],
                    "hours": {"days": [0, 1, 2, 3, 4, 5] if demo else [],
                              "open": "10:00" if demo else "", "close": "20:00" if demo else ""}},
        "booking": {"enabled": demo, "button": "Probar reserva" if demo else "Reservar cita"},
        "placeholders": "Borrador: revisa los datos con el negocio. Las ideas de servicios y la agenda de prueba no son información confirmada.",
        "legal": legal_default(b),
        "about": {"text": "", "ia": False},
    }


def textos_ia(b, c):
    """Webs con IA (si está configurada): titular, subtítulo y «sobre nosotros» usando SOLO datos conocidos."""
    if not llm.disponible("webs"):
        return None, "IA no configurada: se usan plantillas."
    hechos = json.dumps({"nombre": b["name"], "actividad": b["activity"], "zona": b["neighborhood"],
                         "servicios_registrados": [s["name"] for s in c["services"] if s.get("estado") == "registrado"]},
                        ensure_ascii=False)

    def validar(d):
        out = {}
        for k, mx in (("headline", 60), ("sub", 140), ("about", 520)):
            v = llm.sin_inventar(str(d.get(k, "")), hechos)
            if pipeline_web.contenido_ajeno(c["sector"], v):
                raise ValueError("el texto mezcla sectores")
            if re.search(r"reserva(?:r|s)? en linea|cita online|citas online|reserva online|reserva tu hueco|a un clic|24/7",
                         db.words(v)):
                raise ValueError("el texto promete una reserva que no se ha verificado")
            if not v or len(v) > mx:
                raise ValueError("«%s» vacío o demasiado largo (máx %d caracteres)" % (k, mx))
            out[k] = v
        return out
    r, motivo = llm.generar_json("webs", "Eres redactor de webs para negocios locales de Barcelona. Escribes en español de España, cercano y profesional. Usa SOLO los datos que te doy. "
                                 "No inventes servicios, horarios, reservas, años de experiencia, premios, cifras, ofertas, nombres ni afirmaciones sobre el equipo. Responde SOLO con JSON: "
                                 '{"headline":"máx 60 caracteres","sub":"máx 140 caracteres","about":"40 a 70 palabras"}', hechos, validar)
    return r, motivo


def legal_default(b):
    return {"titular": b["name"], "nif": "", "email": b["email"] or "",
            "texto": "Responsable: el titular indicado. Finalidad: gestionar tu cita. Base legal: tu consentimiento. Conservación: el tiempo necesario para la cita y las obligaciones legales. "
                     "Derechos: acceso, rectificación, supresión, oposición y limitación, escribiendo al contacto del negocio. Plantilla orientativa: revísala con un profesional."}


def build(bid, run_id=None):
    b = pipeline_web.negocio(bid)
    s = get_site(bid)
    guardada = (s["content"].get("pipeline") or {}) if s else {}
    if run_id and guardada.get("run_id") == run_id:
        # A crash can land after the atomic site write but before marking the task done.
        return {"version": s["version"], "aprendizajes_aplicados": guardada.get("aprendizajes", []),
                "ia": guardada.get("ia", ""), "avisos": ["Versión ya guardada: se conservó el borrador existente."]}
    f = pipeline_web.ficha_util(bid)
    imgs = pipeline_web.resultado_previo(bid, run_id, "imagenes").get("images") or []
    c = default_content(b, imgs, f)
    try:
        ia, motivo = textos_ia(b, c)
    except (llm.LLMError, OSError, ValueError, TimeoutError):
        ia, motivo = None, "Ollama no terminó o no devolvió datos válidos. Se utilizó la plantilla local del sector."
    if ia:
        c["hero"]["headline"], c["hero"]["sub"], c["about"] = ia["headline"], ia["sub"], {"text": ia["about"], "ia": True}
    applied = []
    for path, value, scope in learn.applicable(bid, learn.sector_of(bid)):
        try:
            # Previously approved service slots only map to the same template, never to an imported list.
            if path.startswith("services.") and f.get("servicios"):
                continue
            if (path == "hero.sub" or path == "about.text") and pipeline_web.contenido_ajeno(c["sector"], str(value)):
                continue
            next_c = set_path(c, path, value)
            if path.startswith("services.") and scope == "negocio":
                _marcar_edicion(next_c, path)
            c = next_c
            applied.append("%s (%s)" % (path, "sector; se queda como sugerencia" if scope == "sector" else "este negocio"))
        except (ValueError, KeyError, IndexError, TypeError):
            pass
    texto_ia = "textos redactados con IA local: revísalos" if ia else motivo
    c["pipeline"] = {"run_id": run_id, "aprendizajes": applied, "ia": texto_ia, "fuentes": pipeline_web.fuentes(b, f)}
    ver = save_site(bid, c, "Borrador para " + (b["activity"] or "actividad pendiente"))
    avisos = [] if imgs else ["No llegaron fotos. Se usó una portada gráfica; puedes sustituirla por una imagen del negocio."]
    return {"version": ver, "aprendizajes_aplicados": applied, "ia": texto_ia, "avisos": avisos}


def save_site(bid, content, note):
    with db.LOCK, closing(db._c()) as conn, conn:
        cur = conn.execute("SELECT version FROM sites WHERE business_id=?", (bid,)).fetchone()
        ver = (cur["version"] if cur else 0) + 1
        js = json.dumps(content, ensure_ascii=False)
        conn.execute("INSERT INTO sites(business_id,content,version) VALUES(?,?,?) ON CONFLICT(business_id) DO UPDATE SET content=excluded.content, version=excluded.version", (bid, js, ver))
        conn.execute("INSERT INTO site_versions(business_id,version,content,note) VALUES(?,?,?,?)", (bid, ver, js, note))
    return ver


def _marcar_edicion(c, path):
    m = re.fullmatch(r"services\.(\d+)\.(name|price|minutes)", path)
    if m:
        row = c["services"][int(m.group(1))]
        if m.group(2) == "name":
            row["estado"] = "editado"
        elif m.group(2) == "price":
            row["precio_confirmado"] = True
        else:
            row["duracion_confirmada"] = True


def get_site(bid):
    r = db.q("SELECT content, version FROM sites WHERE business_id=?", (bid,))
    if not r:
        return None
    c = json.loads(r[0]["content"])
    if "legal" not in c:
        c["legal"] = legal_default(db.q("SELECT * FROM businesses WHERE id=?", (bid,))[0])
    c.setdefault("about", {"text": "", "ia": False})
    return {"content": c, "version": r[0]["version"]}


def versions(bid):
    return db.q("SELECT version, note, created FROM site_versions WHERE business_id=? ORDER BY version DESC", (bid,))


def set_path(content, path, value):
    c = copy.deepcopy(content)
    keys = [int(k) if k.isdigit() else k for k in path.split(".")]
    node = c
    for k in keys[:-1]:
        node = node[k]
    last = keys[-1]
    old = node[last]
    if not isinstance(old, (str, int, float, type(None))) or isinstance(old, bool):
        raise ValueError("Ese campo no se puede editar así.")
    if last == "primary" and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)):
        raise ValueError("El color debe ser como #8b2e3c.")
    if last in ("open", "close") and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(value)):
        raise ValueError("La hora debe ser HH:MM.")
    if last == "price":
        value = float(value)
        if not (0 <= value <= 100000):
            raise ValueError("El precio debe estar entre 0 y 100.000 €.")
    elif last == "minutes":
        value = int(value)
        if value < 15 or value > 480 or value % 15:
            raise ValueError("Los minutos deben ser múltiplo de 15 (15 a 480).")
    else:
        value = str(value).strip()[:300]
    node[last] = value
    return c


def edit(bid, changes):
    s = get_site(bid)
    if not s:
        raise ValueError("Este negocio aún no tiene web.")
    c = s["content"]
    for path, v in changes.items():
        anterior = get_value(c, path)
        c = set_path(c, path, v)
        if anterior != get_value(c, path) or re.fullmatch(r"services\.\d+\.(price|minutes)", path):
            _marcar_edicion(c, path)
    ver = save_site(bid, c, "Edición manual: " + ", ".join(changes))
    for path, v in changes.items():
        learn.propose("webs", bid, path, get_value(c, path), "Lo cambiaste tú en la web")
    return ver


def get_value(c, path):
    for k in path.split("."):
        c = c[int(k) if k.isdigit() else k]
    return c


def replace_image(bid, target, rel):
    s = get_site(bid)
    if not s:
        raise ValueError("Este negocio aún no tiene web.")
    c = copy.deepcopy(s["content"])
    node = c["hero"] if target == "hero" else c["gallery"][int(target.split(".")[1])]
    node.update(image=rel, illustrative=False, credit="Foto autorizada del negocio")
    return save_site(bid, c, "Foto sustituida en " + target)


def restore(bid, version):
    r = db.q("SELECT content FROM site_versions WHERE business_id=? AND version=?", (bid, int(version)))
    if not r:
        raise ValueError("Versión inexistente.")
    return save_site(bid, json.loads(r[0]["content"]), "Restaurada la versión %s" % version)


def hours_text(h):
    d = h.get("days") or []
    if not d or not h.get("open") or not h.get("close"):
        return ""
    days = "%s–%s" % (DAYS[d[0]], DAYS[d[-1]]) if d == list(range(d[0], d[-1] + 1)) and len(d) > 1 else ", ".join(DAYS[i] for i in d)
    return "%s · %s a %s" % (days, h["open"], h["close"])



def servicios_publicos(c):
    """List only services saved for this business, never examples or legacy demo defaults."""
    legacy = "sector" not in c and "valores de ejemplo" in str(c.get("placeholders", ""))
    return [] if legacy else [s for s in c.get("services", []) if s.get("estado") in {"registrado", "editado"}]


def horario_publico(c):
    return " · ".join(c["contact"].get("horarios_publicos") or [])


def enlace_publico(bid):
    f = pipeline_web.ficha_util(bid)
    u = completar.url_publica(f.get("reserva"))
    return u if f.get("estado_reserva") == "online" and u.startswith("https://") else ""


TEMPLATE = """<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
%%ROBOTS%%<title>%%TITLE%%</title><style>:root{--p:%%PRIMARY%%;--soft:%%SOFT%%}%%CSS%%</style></head><body>
%%EXPORTNOTE%%
<div class="top wrap"><span class="brand">%%HEADLINE%%</span><nav aria-label="Navegación">%%NAV%%</nav></div>
<main class="wrap">
<header class="hero"><div class="copy"><p class="kicker">%%SECTOR%%</p><h1>%%HEADLINE%%</h1><p class="lede">%%SUB%%</p>
<div class="actions">%%BOOKBTN%%<a class="btn alt" href="#servicios">Ver servicios</a></div></div>%%VISUAL%%</header>
<section class="panel" id="servicios"><p class="kicker">Qué puedes consultar</p><h2>%%SERVICETITLE%%</h2>%%SERVICES%%</section>
%%ABOUT%%
%%GALLERY%%
<section class="panel" id="contacto"><div class="band"><p class="kicker">Visita y contacto</p><h2>Información práctica</h2>%%CONTACT%%</div></section>
%%BOOKING%%
</main>
<footer id="legal" class="foot wrap"><section><details><summary>Aviso legal y privacidad</summary><p>Titular: %%LTITULAR%% · NIF/CIF: %%LNIF%% · Contacto: %%LEMAIL%%</p><p>%%LTEXTO%%</p></details></section></footer>
</body></html>"""

BOOKING = """<section class="panel" id="reservar"><h2>Simulación de citas</h2><div id="sim">%%SIMTEXT%%</div>
<label>Servicio<br><select id="svc">%%OPTIONS%%</select></label><br><label>Día<br><input type="date" id="day"></label>
<div id="slots"></div><label>Nombre<br><input id="nm" maxlength="80"></label><br><label>Teléfono<br><input id="ph" maxlength="20" inputmode="tel"></label><br>
<label><input type="checkbox" id="cs"> Acepto que se traten mis datos para gestionar la cita (<a href="#legal">privacidad</a>)</label><br><button class="btn" id="go">Confirmar reserva</button><div id="msg" role="status"></div></section>
<script>
const API=%%API%%,BID=%%BID%%;let rid=(self.crypto&&crypto.randomUUID)?crypto.randomUUID():String(Date.now())+Math.random(),time="";
const $=i=>document.getElementById(i);$("day").min=new Date().toISOString().slice(0,10);
async function load(){time="";$("slots").innerHTML="";if(!$("day").value)return;
 try{const r=await fetch(API+"/api/public/"+BID+"/slots?date="+$("day").value+"&service="+encodeURIComponent($("svc").value));const j=await r.json();
 $("slots").innerHTML=j.slots.length?"":"No quedan huecos ese día.";
 j.slots.forEach(s=>{const b=document.createElement("button");b.textContent=s;b.onclick=()=>{time=s;[...$("slots").children].forEach(x=>x.classList.toggle("on",x===b))};$("slots").appendChild(b)})}
 catch(e){$("slots").textContent="No se pudo consultar la agenda."}}
$("day").onchange=load;$("svc").onchange=load;
$("go").onclick=async()=>{const m=$("msg");if(!time){m.textContent="Elige un hueco.";return}
 m.textContent="Guardando en la agenda…";
 try{const r=await fetch(API+"/api/public/"+BID+"/book",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({request_id:rid,name:$("nm").value,phone:$("ph").value,consent:$("cs").checked,service:$("svc").value,date:$("day").value,time})});
 const j=await r.json();if(j.ok){m.textContent="Reserva confirmada: "+j.booking.service+", "+j.booking.start.replace("T"," a las ")+(j.simulated?" (simulación)":"");rid=String(Date.now())+Math.random();load()}
 else{m.textContent=j.error;load()}}catch(e){m.textContent="No hay conexión: la reserva NO está confirmada. Puedes pulsar de nuevo sin riesgo de duplicarla."}};
</script>"""


def _agenda_texto(bid):
    from . import booking
    if booking.mode_for(bid) == "google":
        return "Agenda conectada a Google Calendar (calendario privado de pruebas)."
    return "SIMULACIÓN: la agenda es de prueba (no es Google Calendar). Las citas no son reales."


def _js(x):
    return json.dumps(x).replace("</", "<\\/")


def render(bid, c, media_prefix, api_base="", *, export=None, booking_url=""):
    e = html.escape
    c = dict(c, legal=c.get("legal") or legal_default(db.q("SELECT * FROM businesses WHERE id=?", (bid,))[0]))

    sector = c.get("sector", "general")
    etiqueta, color, soft, _ = presentacion_web.perfil(sector)
    moderno = "sector" in c
    legado_demo = not moderno and str(c.get("placeholders", "")).startswith("Servicios, precios y horario son valores de ejemplo")
    servicios = []
    hay_servicios = False
    for servicio in c["services"]:
        ejemplo = servicio.get("estado") == "ejemplo" or legado_demo
        if export == "final" and ejemplo:
            continue
        hay_servicios |= not ejemplo
        detalles = ["Idea por confirmar"] if ejemplo else []
        if not ejemplo and servicio.get("duracion_confirmada"):
            detalles.append("%d min" % servicio["minutes"])
        if not ejemplo and servicio.get("precio_confirmado"):
            detalles.append("%g €" % servicio["price"])
        servicios.append("<li><strong>%s</strong>%s</li>" % (
            e(servicio["name"]), "<small>%s</small>" % e(" · ".join(detalles)) if detalles else ""))
    service_title = "Servicios" if hay_servicios or not servicios else "Propuesta de servicios"
    service_cards = ('<ul class="cards">' + "".join(servicios) + '</ul>' if servicios
                     else "<p>Consulta los servicios disponibles con el negocio.</p>")
    contacto = []
    telefono = c["contact"]["phone"] or ""
    if digits := db.digits(telefono):
        tel = ("+" if telefono.strip().startswith("+") else "") + digits
        contacto.append(('Teléfono', '<a href="tel:%s">%s</a>' % (e(tel), e(telefono))))
    if c["contact"]["address"] and not (legado_demo and c["contact"]["address"] in ("Barcelona",)):
        contacto.append(("Dirección", e(c["contact"]["address"])))
    horas = c["contact"].get("horarios_publicos") or []
    if horas:
        contacto.append(("Horario publicado", " · ".join(e(h) for h in horas)))
    elif not moderno and not legado_demo and (h := hours_text(c["contact"]["hours"])):
        contacto.append(("Horario", e(h)))
    img_gal = [g for g in c["gallery"] if g.get("image")]
    from urllib.parse import quote
    gallery = "".join('<figure><img src="%s" alt="%s" loading="lazy"><figcaption>%s%s%s</figcaption></figure>'
                      % (e(media_prefix + quote(g["image"], safe="/")), e(g.get("caption") or "Imagen de la galería"),
                         e(g.get("caption") or ""), ' <span class="tag">Imagen ilustrativa</span>' if g.get("illustrative") else "",
                         '<br><small>%s</small>' % e(g["credit"]) if g.get("credit") else "") for g in img_gal)
    bk = ""
    book_btn = ""
    draft = export != "final"
    subtitle = c["hero"]["sub"]
    if export == "final" and not booking_url:
        # Legacy auto-generated pages promised demo reservations in this stock sentence.
        subtitle = subtitle.removesuffix(" Reserva tu hueco en un minuto.")
    if export is None and c["booking"]["enabled"]:
        book_btn = '<a class="btn" href="#reservar">%s</a>' % e(c["booking"]["button"] or "Probar reserva")
        opts = "".join("<option>%s</option>" % e(x["name"]) for x in c["services"])
        bk = (BOOKING.replace("%%SIMTEXT%%", _agenda_texto(bid))
              .replace("%%OPTIONS%%", opts).replace("%%API%%", _js(api_base)).replace("%%BID%%", _js(bid)))
    elif export == "final" and booking_url:
        book_btn = '<a class="btn" href="%s" rel="noopener noreferrer">%s</a>' % (
            e(booking_url), e(c["booking"]["button"] or "Reservar cita"))
    elif telefono and db.digits(telefono):
        book_btn = '<a class="btn" href="tel:%s">Llamar</a>' % e(tel)
    else:
        book_btn = '<a class="btn" href="#contacto">Ver información</a>'
    about = (c.get("about") or {}).get("text") or ""
    about_section = ("<section class=\"panel\" id=\"nosotros\"><p class=\"kicker\">El negocio</p>"
                     "<h2>Sobre nosotros</h2><p>%s</p></section>" % e(about)) if about else ""
    gallery_section = ('<section class="panel" id="galeria"><p class="kicker">Imágenes</p><h2>Galería</h2>'
                       '<div class="gal">%s</div></section>' % gallery) if gallery else ""
    nav = '<a href="#servicios">Servicios</a>' + ('<a href="#nosotros">Nosotros</a>' if about else "")
    if gallery:
        nav += '<a href="#galeria">Galería</a>'
    nav += '<a href="#contacto">Contacto</a>'
    tokens = {
        "%%ROBOTS%%": '<meta name="robots" content="noindex,nofollow">' if draft else "",
        "%%EXPORTNOTE%%": (
            '<aside class="export-draft">BORRADOR DE DEMOSTRACIÓN · No publicar. '
            + ('Reservas desactivadas.' if export == "borrador" else 'Los datos pendientes no están confirmados.')
            + '</aside>') if draft else "",
        "%%TITLE%%": e(c["hero"]["headline"]), "%%HEADLINE%%": e(c["hero"]["headline"]),
        "%%PRIMARY%%": presentacion_web.color_seguro(c["brand"]["primary"], color), "%%SOFT%%": soft,
        "%%CSS%%": presentacion_web.CSS, "%%SECTOR%%": e(etiqueta), "%%NAV%%": nav,
        "%%SUB%%": e(subtitle), "%%VISUAL%%": presentacion_web.portada(c["hero"], media_prefix, etiqueta),
        "%%BOOKBTN%%": book_btn, "%%SERVICETITLE%%": service_title, "%%SERVICES%%": service_cards,
        "%%GALLERY%%": gallery_section, "%%ABOUT%%": about_section, "%%BOOKING%%": bk,
        "%%CONTACT%%": ('<ul class="facts">' + "".join("<li><strong>%s</strong>%s</li>" % x for x in contacto) + "</ul>")
                      if contacto else ("<p>Contacto por confirmar.</p>" if draft else "<p>Consulta con el negocio.</p>"),
        "%%LTITULAR%%": e(c["legal"]["titular"]), "%%LNIF%%": e(c["legal"]["nif"] or "(pendiente)"),
        "%%LEMAIL%%": e(c["legal"]["email"] or c["contact"]["phone"] or ""), "%%LTEXTO%%": e(c["legal"]["texto"]),
    }
    return re.sub(r"%%[A-Z]+%%", lambda m: tokens[m[0]], TEMPLATE)


def render_served(bid):
    s = get_site(bid)
    return render(bid, s["content"], "/media/%d/" % bid) if s else None


def _fingerprint(site):
    content = json.dumps(site["content"], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _enlace_confirmable(bid):
    # "enlace_visible" means it was found, not that it accepts online reservations.
    return enlace_publico(bid)


def _estado_exportacion(bid, site):
    link = _enlace_confirmable(bid) if site else ""
    status = {"version": site["version"] if site else None, "confirmado": False,
              "modo_reserva": "", "enlace_reserva": link, "puede_exportar": False}
    if not site:
        return status
    row = db.q("SELECT * FROM site_export_reviews WHERE business_id=?", (bid,))
    if row:
        review = row[0]
        if (review["version"] == site["version"] and review["fingerprint"] == _fingerprint(site)
            and (review["modo_reserva"] == "sin_reservas" or
                 (review["modo_reserva"] == "enlace_publico" and link and link == review["enlace_reserva"]))):
            status.update(confirmado=True, puede_exportar=True, modo_reserva=review["modo_reserva"])
    return status


def estado_exportacion(bid):
    """Estado local y enlace que se puede confirmar, sin llamar al proveedor."""
    with db.LOCK:
        return _estado_exportacion(bid, get_site(bid))


def confirmar_exportacion(bid, datos):
    """Registra revisión expresa de datos y destino de reservas para esta versión."""
    with db.LOCK:
        site = get_site(bid)
        if not site:
            raise ValueError("Este negocio aún no tiene web.")
        version = datos.get("version")
        if type(version) is not int or version != site["version"]:
            raise ValueError("La versión cambió. Vuelve a revisar la web actual.")
        if datos.get("datos_confirmados") is not True:
            raise ValueError("Confirma los precios, servicios, horario y datos de contacto mostrados.")
        modo = datos.get("modo_reserva")
        link = ""
        if modo == "enlace_publico":
            link = _enlace_confirmable(bid)
            if not link or datos.get("enlace_reserva") != link:
                raise ValueError("Confirma el enlace HTTPS de reserva online guardado en la ficha del negocio.")
        elif modo != "sin_reservas":
            raise ValueError("Elige sin reservas o el enlace público confirmado. La agenda local no se exporta.")
        db.ex("""INSERT INTO site_export_reviews(business_id,version,fingerprint,modo_reserva,enlace_reserva)
                 VALUES(?,?,?,?,?) ON CONFLICT(business_id) DO UPDATE SET version=excluded.version,
                 fingerprint=excluded.fingerprint, modo_reserva=excluded.modo_reserva,enlace_reserva=excluded.enlace_reserva""",
              (bid, version, _fingerprint(site), modo, link))
        return _estado_exportacion(bid, site)


def export_zip(bid, final=False):
    with db.LOCK:
        s = get_site(bid)
        if not s:
            raise ValueError("Este negocio aún no tiene web.")
        c = s["content"]
        link = ""
        if final:
            estado = _estado_exportacion(bid, s)
            if not estado["puede_exportar"]:
                raise ValueError("Confirma los datos y la opción de reserva para la versión actual antes de exportar la web final.")
            if estado["modo_reserva"] == "enlace_publico":
                link = estado["enlace_reserva"]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("index.html", render(bid, c, "media/", export="final" if final else "borrador", booking_url=link))
            if final:
                nota = ("La web no se ha publicado. " + (
                    "El botón de reserva abre el proveedor público aprobado. " if link else
                    "La web no ofrece reservas online. ") +
                    "El formulario y la agenda de pruebas de Agente Bieleo no se incluyen. Revisa el aviso legal y las imágenes antes de publicar.")
            else:
                nota = "BORRADOR DE DEMOSTRACIÓN. No publicar. Los datos pueden ser de ejemplo y las reservas están desactivadas."
            z.writestr("LEEME.txt", nota + "\n")
            base = (db.DATA / "media" / str(bid)).resolve()
            for rel in dict.fromkeys([c["hero"]["image"]] + [g["image"] for g in c["gallery"]]):
                p = (base / rel).resolve()
                if rel and p.is_relative_to(base) and p.is_file():
                    z.write(p, "media/" + p.relative_to(base).as_posix())
        return buf.getvalue()
