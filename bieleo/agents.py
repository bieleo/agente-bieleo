"""Oficina de agentes: Coordinador, 13 especialistas y ejecución de encargos con estado, entregas y reanudación."""
import json
import threading
import time
import uuid
from contextlib import closing

from . import db, herramientas, images, learn, llm, pipeline_web, sitebuilder

PACE = 0.6  # pausa para poder ver trabajar a los agentes; los tests la ponen a 0


class MissingData(Exception):
    def __init__(self, fields):
        self.fields = fields
        super().__init__("Falta: " + ", ".join(fields))


def T(nombre, descripcion, coste="gratis, local"):
    return {"nombre": nombre, "descripcion": descripcion, "coste": coste}


def A(key, name, job, tools, phase, settings="Sin ajustes todavía."):
    return dict(key=key, name=name, job=job, tools=tools, phase=phase, active=phase <= 3, settings=settings)


AGENTS = [
    A("buscador", "Buscador", "Busca negocios por barrio, zona y actividad en fuentes públicas y anota de dónde sale cada dato. La web nunca se da por inexistente solo porque falte el dato.",
      [T("Radar OpenStreetMap", "Barrios con su polígono real; busca por categoría y por nombre.", "gratis, necesita internet"),
       T("Overture Places", "Datos abiertos importados a tu PC; permite buscar sin una API de pago.", "gratis, local"),
       T("Comprobar web", "Comprueba si la web guardada responde; nunca marca «no encontrada» por su cuenta.", "gratis, necesita internet"),
       T("Diagnóstico de web", "Revisa la página principal: móvil, HTTPS, reservas, WhatsApp, actualización.", "gratis, necesita internet")], 2,
      "Caché de 7 días y máximo 1 consulta por segundo a los servidores públicos."),
    A("crm", "CRM", "Revisa la ficha del negocio antes de cada encargo: duplicados y datos que faltan. Pregunta solo por el dato que falta.",
      [T("Detector de duplicados", "Por nombre y teléfono."), T("Revisión de ficha", "El teléfono no bloquea un borrador; separa datos confirmados y pendientes.")], 1),
    A("plataforma", "Plataforma", "Comprueba las conexiones (agenda, Ollama, ComfyUI, OpenStreetMap) y hace copias de seguridad. Los canales de atención llegan en la fase 3.",
      [T("Estado de conexiones", "Qué responde y qué cuesta cada servicio."), T("Google Calendar", "OAuth con permiso mínimo y un calendario privado por negocio (apagado hasta que lo conectes).", "gratis"),
       T("WhatsApp (API oficial)", "Webhook con firma verificada; apagado hasta configurarlo.", "de pago según volumen"),
       T("Claves protegidas", "Tokens cifrados con DPAPI en Windows."), T("Copia de seguridad", "Zip con la base de datos y las fotos (contiene datos de clientes).")], 2),
    A("calidad", "Calidad", "Comprueba que la web funciona: textos, imágenes, contacto, botón de reserva y huecos de agenda.", [T("Comprobaciones de la web", "Comprueba el sector, lo que se renderiza y los datos pendientes para publicar.")], 1),
    A("interfaz", "Interfaz", "Revisa que la web se vea bien en móvil y sea accesible: etiquetas, texto alternativo y contraste.",
      [T("Revisión móvil y accesibilidad", "Viewport, alt, etiquetas y contraste WCAG.")], 2),
    A("legal", "Legal", "Revisa el aviso legal y la privacidad de la web y te avisa de los riesgos antes de contactar a un negocio (orientativo, no es asesoramiento legal).",
      [T("Revisión legal de la web", "Privacidad, consentimiento y NIF del titular."), T("Revisión de contacto", "LSSI, lista Robinson, origen de los datos.")], 2),
    A("comercial", "Comercial", "Prepara borradores de propuesta y programa un seguimiento. Nunca envía nada.",
      [T("Borrador de propuesta", "Texto basado solo en datos comprobados (incluye el diagnóstico de su web); crea nota de propuesta y seguimiento a 7 días."),
       T("IA opcional", "Redacta el párrafo personalizado; si la IA falla o inventa datos, se usa la plantilla.", "gratis, local")], 2),
    A("contratos", "Contratos", "Redacta el borrador de contrato de servicios (web + reservas + mantenimiento) con el anexo de encargado del tratamiento de datos. Orientativo: revísalo con un abogado.",
      [T("Contrato en .docx", "Plantilla en español con los campos pendientes resaltados en amarillo."), T("Anexo RGPD art. 28", "Encargo de tratamiento para las reservas y mensajes de los clientes del negocio.")], 2,
      "Tus datos como proveedor se guardan en Conexiones."),
    A("publicidad", "Publicidad", "Crea carteles y creatividades (cuadrado, vertical, story, horizontal, A4) con la marca del negocio, listos para exportar. Nunca publica ni gasta nada.",
      [T("Cartel editable", "Marca, textos, imagen y formato editables; exporta a SVG y PNG.", "gratis, local"), T("Sugerencias de titulares", "Plantillas y, si hay IA, variantes validadas sin inventar ofertas.", "gratis, local"), T("Openverse", "Busca fotos reutilizables con autor, licencia y fuente.", "gratis, necesita internet")], 2,
      "Las imágenes ilustrativas llevan la etiqueta «Imagen ilustrativa»."),
    A("analista", "Analista", "Resume el estado: negocios por etapa, webs, reservas, seguimientos vencidos y aprendizajes pendientes.", [T("Resumen", "Cuadro de mando en la Oficina.")], 2),
    A("webs", "Webs", "Monta la web (portada, servicios, galería, contacto, reserva, privacidad) con todo editable y con historial de versiones. Reutiliza los aprendizajes que hayas aprobado.",
      [T("8B", "Prepara un borrador genérico con confirmación; no cambia tu web.", "gratis para borradores, necesita internet"), T("Plantillas de web", "Genera y versiona la web."), T("Aprendizajes", "Aplica los ajustes aprobados de este negocio o de su sector."),
       T("IA opcional", "Titular, subtítulo y «sobre nosotros» solo con datos reales; valida que no invente cifras.", "gratis, local")], 1,
      "IA: configúrala en Conexiones (recomendado: Ollama con un modelo de ~8B)."),
    A("video", "Vídeo", "Monta vídeos cortos por escenas (portada, servicios, fotos, horario, reserva) adaptables a cada red. Se ven y se graban en tu navegador, sin música.",
      [T("FFmpeg", "Recorta clips locales, prepara formato vertical o añade una pista SRT.", "gratis, local; necesita instalación"), T("Guion por escenas", "Escenas editables: textos, imagen, duración y efecto.", "gratis, local"), T("Grabación en el navegador", "MP4 o WebM según tu navegador; sin instalar nada.", "gratis, local")], 2,
      "Añade la música con licencia en la app de cada red."),
    A("imagenes", "Imágenes", "Usa fotos autorizadas del negocio; para lo que falte genera ilustraciones locales marcadas como ilustrativas.",
      [T("Openverse", "Busca por tema y conserva la atribución: revisa la licencia del original.", "gratis, necesita internet"), T("Fotos autorizadas", "Prioridad a las fotos que subas."), T("Ilustraciones locales", "Escenas del sector marcadas como ilustrativas.")], 1,
      "Usa Openverse para referencias con licencia o las ilustraciones locales de la app."),
    A("automatizaciones", "Automatizaciones", "Crea y configura un asistente de atención distinto para cada negocio: servicios, horarios, preguntas frecuentes, reservas en la agenda y derivación a una persona.",
      [T("Constructor de asistentes", "Configuración por negocio, editable y con botón de parada."), T("Simulador", "Prueba las conversaciones sin enviar nada a nadie.", "gratis, local"),
       T("WhatsApp", "Canal real tras la comprobación de Calidad (Instagram y teléfono: pendientes).", "de pago según volumen"),
       T("IA opcional", "Solo responde con los datos del negocio; si no los tiene, deriva a una persona.", "gratis, local")], 3,
      "Cada negocio tiene su propio asistente."),
]
AG = {a["key"]: a for a in AGENTS}
COORDINATOR = {"name": "Coordinador", "job": "Recibe el encargo, lo reparte entre los especialistas y conecta sus entregas (Imágenes → Webs → Calidad)."}


# ---- pasos del encargo web ----
def step_ficha(bid, run_id):
    b = pipeline_web.negocio(bid)
    if not b["name"].strip():
        raise MissingData(["nombre"])
    # Do not place other businesses' names or contacts into a handoff.
    return {"duplicados_posibles": len(db.find_duplicates(b, exclude=bid)),
            "pendientes": pipeline_web.pendientes(b, pipeline_web.ficha_util(bid))}


def step_imagenes(bid, run_id):
    return images.prepare(bid, run_id)


def step_web(bid, run_id):
    return sitebuilder.build(bid, run_id)


def step_calidad(bid, run_id):
    s = sitebuilder.get_site(bid)
    if not s:
        raise RuntimeError("No hay una web para revisar; vuelve a ejecutar Webs.")
    b = pipeline_web.negocio(bid)
    f = pipeline_web.ficha_util(bid)
    c = s["content"]
    sector = pipeline_web.tipo_sector(b["activity"])
    checks = []

    def chk(n, ok, detail=""):
        checks.append({"name": n, "ok": bool(ok), "detail": detail})

    chk("Titular y subtítulo", c["hero"]["headline"].strip() and c["hero"]["sub"].strip())
    criticos = {x["name"] for x in checks if not x["ok"]}
    portada_y_texto = " ".join((c["hero"]["headline"], c["hero"]["sub"], c["about"]["text"]))
    ideas = " ".join(x["name"] for x in c["services"] if x.get("estado") != "registrado")
    ajeno = pipeline_web.contenido_ajeno(sector, portada_y_texto + " " + ideas)
    chk("Sector y contenido", c.get("sector", sector) == sector and not ajeno,
        ("Se encontró contenido propio de otro sector: " + ajeno) if ajeno else b["activity"] or "Actividad pendiente; se usó un diseño general.")
    if not checks[-1]["ok"]:
        criticos.add(checks[-1]["name"])
    chk("Servicios descritos", any(s.get("name", "").strip() for s in c["services"]),
        "Hay sugerencias sin confirmar." if any(s.get("estado") == "ejemplo" for s in c["services"]) else "Revisa los nombres y los datos guardados.")
    base = (db.DATA / "media" / str(bid)).resolve()
    allimg = [i for i in [c["hero"], *c["gallery"]] if i.get("image")]
    miss = [i["image"] for i in allimg if not (base / i["image"]).resolve().is_relative_to(base)
            or not (base / i["image"]).is_file()]
    chk("Archivos de imagen referenciados", not miss, ", ".join(miss) or ("Sin imágenes; el borrador sigue." if not allimg else "Archivos locales disponibles."))
    if miss:
        criticos.add(checks[-1]["name"])
    chk("Imágenes acreditadas o ilustrativas", all(i["illustrative"] or i["credit"] for i in allimg))
    if not checks[-1]["ok"]:
        criticos.add(checks[-1]["name"])
    page = sitebuilder.render(bid, c, "/media/%d/" % bid, export="borrador")
    chk("La página renderiza sus secciones de borrador",
        all(x in page for x in ('aria-label="Navegación"', 'id="servicios"', 'id="contacto"', 'id="legal"'))
        and (not any(g.get("image") for g in c["gallery"]) or 'id="galeria"' in page)
        and 'id="reservar"' not in page and 'name="viewport"' in page)
    if not checks[-1]["ok"]:
        criticos.add(checks[-1]["name"])
    chk("Contacto comprobable antes de publicar", bool(c["contact"]["phone"] or c["legal"]["email"]),
        "No bloquea el borrador; no se ha inventado un teléfono.")
    link_ok = bool(f.get("estado_reserva") == "online" and str(f.get("reserva") or "").startswith("https://"))
    chk("Opción de reservas para la web final", link_ok,
        "Enlace HTTPS comprobado en la ficha; pendiente de aprobación de esta versión." if link_ok else
        "Confirma un enlace real o exporta sin reservas. La agenda de pruebas no se publica.")
    avisos = ["Estas pruebas revisan el borrador, no lo aprueban para producción. No se consultó ni escribió en ninguna agenda."]
    for key, label in (("interfaz", "Interfaz"), ("legal", "Legal")):
        anterior = pipeline_web.resultado_previo(bid, run_id, key)
        if not anterior or any(not v.get("ok") for v in anterior.get("checks", [])):
            avisos.append(label + " tiene una revisión pendiente antes de publicar.")
    if criticos:
        avisos.append("Corrige: " + "; ".join(sorted(criticos)) + ".")
    return {"version": s["version"], "checks": checks, "avisos": avisos,
            "estado": "requiere_revision" if criticos else "borrador_apto", "listo_publicacion": False,
            "pendientes": pipeline_web.pendientes(b, f)}


def step_interfaz(bid, run_id):
    return herramientas.revisar_interfaz(bid)


def step_legal(bid, run_id):
    r = herramientas.revisar_legal_web(bid)
    c = sitebuilder.get_site(bid)["content"]
    if not c["booking"]["enabled"]:
        for chk in r["checks"]:
            if chk["name"] == "Casilla de consentimiento en la reserva":
                chk.update(ok=True, detail="No aplica: el borrador no incluye formulario de reservas.")
    return r


WEB_PLAN = [
    ("ficha", "crm", "Revisar la ficha del negocio", [], step_ficha),
    ("imagenes", "imagenes", "Preparar imágenes (autorizadas o ilustrativas)", ["ficha"], step_imagenes),
    ("web", "webs", "Montar la web con reservas", ["ficha", "imagenes"], step_web),
    ("interfaz", "interfaz", "Revisar móvil, accesibilidad y legibilidad", ["web"], step_interfaz),
    ("legal", "legal", "Revisar aviso legal y privacidad de la web", ["web"], step_legal),
    ("calidad", "calidad", "Comprobar que la web funciona", ["web", "interfaz", "legal"], step_calidad),
]
STEPS = {k: fn for k, _, _, _, fn in WEB_PLAN}

_active = {}
_alock = threading.RLock()
_FALLOS = {"fallida", "falta_dato", "omitida"}
_TERMINADOS = _FALLOS | {"hecha"}
_OPCIONALES = {"web": {"imagenes"}, "calidad": {"interfaz", "legal"}}


def request_web(bid):
    with _alock:
        cur = runs(bid)
        if cur["run_id"] in _active and any(t["status"] in ("pendiente", "trabajando") for t in cur["tasks"]):
            return cur["run_id"]
        if cur["interrumpido"] or cur["reanudable"]:
            resume(cur["run_id"])
            return cur["run_id"]
        run_id = uuid.uuid4().hex[:12]
        with db.LOCK, closing(db._c()) as conn, conn:
            conn.executemany("INSERT INTO tasks(business_id,run_id,key,agent,title,deps) VALUES(?,?,?,?,?,?)",
                             [(bid, run_id, key, agent, title, json.dumps(deps))
                              for key, agent, title, deps, _ in WEB_PLAN])
        _start(run_id)
        return run_id


def resume(run_id):
    with _alock:
        if run_id in _active and db.q("SELECT 1 FROM tasks WHERE run_id=? AND status IN ('pendiente','trabajando') LIMIT 1", (run_id,)):
            return
        rows = db.q("SELECT business_id FROM tasks WHERE run_id=? LIMIT 1", (run_id,))
        if not rows or runs(rows[0]["business_id"])["run_id"] != run_id:
            raise ValueError("Solo se puede reanudar el último encargo de este negocio.")
        db.ex("UPDATE tasks SET status='pendiente', error='' WHERE run_id=? AND business_id=? "
              "AND status IN ('fallida','falta_dato','omitida','trabajando')", (run_id, rows[0]["business_id"]))
        # A previous worker may still be leaving its loop; invalidate its token.
        _active.pop(run_id, None)
        _start(run_id)


def _start(run_id):
    with _alock:
        if run_id in _active:
            return
        turno = object()
        _active[run_id] = turno
    try:
        threading.Thread(target=_run, args=(run_id, turno), daemon=True).start()
    except RuntimeError:
        with _alock:
            if _active.get(run_id) is turno:
                _active.pop(run_id, None)
        raise


def _set(tid, status, result=None, error=""):
    db.ex("UPDATE tasks SET status=?, result=COALESCE(?,result), error=?, updated=CURRENT_TIMESTAMP WHERE id=?",
          (status, json.dumps(result, ensure_ascii=False) if result is not None else None, error, tid))


def _registrar(t, status, result=None, error="", pendientes=()):
    r = result if isinstance(result, dict) else {}
    sig = [AG[agent]["name"] for _, agent, _, deps, _ in WEB_PLAN if t["key"] in deps]
    if t["key"] == "calidad" and r.get("estado") == "requiere_revision":
        r["handoff"] = pipeline_web.entrega(t, r, sig, pendientes)
        r["handoff"]["siguiente"] = "Corrige los avisos indicados antes de confirmar la web; el borrador se conserva."
    else:
        r["handoff"] = pipeline_web.entrega(t, r, sig, pendientes)
    _set(t["id"], status, r, error)


def _run(run_id, turno):
    try:
        while True:
            with _alock:
                if _active.get(run_id) is not turno:
                    return
                tasks = db.q("SELECT * FROM tasks WHERE run_id=? ORDER BY id", (run_id,))
                status = {t["key"]: t["status"] for t in tasks}
                nombres = {t["key"]: AG.get(t["agent"], {}).get("name", t["agent"]) for t in tasks}
                nxt = None
                for t in tasks:
                    if t["status"] != "pendiente":
                        continue
                    deps = pipeline_web.leer_deps(t["deps"])
                    opc = _OPCIONALES.get(t["key"], set())
                    fallos = [d for d in deps if d not in opc and status.get(d, "omitida") in _FALLOS]
                    if fallos:
                        espera = ", ".join(nombres.get(d, d) for d in fallos)
                        motivo = "Espera a " + espera + ". Reanuda después de corregir ese paso; no se repite lo ya hecho."
                        _registrar(t, "omitida", error=motivo,
                                   pendientes=[{"campo": "entrega previa", "responsable": espera, "accion": motivo}])
                        status[t["key"]] = "omitida"
                    elif all(status.get(d) == "hecha" or (d in opc and status.get(d) in _TERMINADOS) for d in deps):
                        nxt = t
                        break
                if nxt is None:
                    return
                _set(nxt["id"], "trabajando")
            time.sleep(PACE)
            try:
                if db.get_setting("sim_task_fail") == nxt["agent"]:
                    db.set_setting("sim_task_fail", "")
                    raise RuntimeError("El motor de IA se ha cortado (fallo simulado). Reanuda desde este paso.")
                _registrar(nxt, "hecha", STEPS[nxt["key"]](nxt["business_id"], run_id))
            except MissingData as e:
                _registrar(nxt, "falta_dato", error=str(e),
                           pendientes=[{"campo": k, "responsable": "Tú / CRM", "accion": "Añade el dato a la ficha y pulsa Reanudar."}
                                       for k in e.fields])
            except Exception as e:
                msg = str(e)[:320] or type(e).__name__
                _registrar(nxt, "fallida", error=msg, pendientes=[{
                    "campo": "ejecución", "responsable": nombres[nxt["key"]],
                    "accion": msg + " Revisa el error y pulsa Reanudar."
                }])
    finally:
        with _alock:
            if _active.get(run_id) is turno:
                _active.pop(run_id, None)


def runs(bid):
    r = db.q("SELECT run_id FROM tasks WHERE business_id=? ORDER BY id DESC LIMIT 1", (bid,))
    if not r:
        return {"run_id": None, "tasks": [], "trace": [], "reanudable": False, "interrumpido": False}
    run_id = r[0]["run_id"]
    t = db.q("SELECT id,key,agent,title,status,error,result,deps,updated FROM tasks "
             "WHERE business_id=? AND run_id=? ORDER BY id", (bid, run_id))
    for x in t:
        x["result"] = json.loads(x["result"] or "{}")
        x["handoff"] = x["result"].get("handoff")
        x["deps"] = pipeline_web.leer_deps(x["deps"])
    with _alock:
        vivo = run_id in _active
    sin_terminar = any(x["status"] in ("pendiente", "trabajando") for x in t)
    interrumpido = not vivo and sin_terminar
    return {"run_id": run_id, "tasks": t, "trace": [x["handoff"] for x in t if x["handoff"]],
            "interrumpido": interrumpido,
            "reanudable": interrumpido or (not sin_terminar and any(x["status"] in _FALLOS for x in t))}


def overview():
    rows = db.q("SELECT t.id,t.agent,t.title,t.status,t.error,t.result,t.business_id,t.run_id,b.name AS business FROM tasks t JOIN businesses b ON b.id=t.business_id ORDER BY t.id DESC")
    with _alock:
        vivos = set(_active)
    out = []
    for a in AGENTS:
        mine = [r for r in rows if r["agent"] == a["key"]]
        if any(r["status"] == "trabajando" and r["run_id"] in vivos for r in mine):
            state = "trabajando"
        elif mine and mine[0]["status"] in ("fallida", "falta_dato"):
            state = mine[0]["status"]
        else:
            state = "libre" if a["active"] else "pendiente (fase %d)" % a["phase"]
        logs = db.q("SELECT title,status,detail AS error,'' AS business,business_id FROM activity_log WHERE agent=? ORDER BY id DESC LIMIT 8", (a["key"],))
        know = db.q("SELECT path,value,scope FROM learnings WHERE agent=? AND status='aprobada' ORDER BY id DESC LIMIT 8", (a["key"],))
        ia = llm.get_cfg(a["key"]) if a["key"] in llm.AGENTES_IA else None
        out.append(dict(a, state=state, ia=ia, learnings=know, log=logs, tasks=[{k: r[k] for k in ("title", "status", "error", "business", "business_id")} for r in mine[:15]]))
    busy = sum(1 for r in rows if r["status"] in ("pendiente", "trabajando") and r["run_id"] in vivos)
    return {"coordinador": dict(COORDINATOR, pendientes=busy), "agents": out}
