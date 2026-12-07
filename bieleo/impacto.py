"""Revisión local de dependencias entre ficha y borradores. Sin modelos ni envíos."""
import hashlib
import json
from contextlib import closing

from . import completar, db

GRUPOS = {"web": "Web", "cartel": "Publicidad", "video": "Vídeo", "asistente": "Asistente (simulador)"}
CAMPOS = {"servicios": "Servicios y precios", "horarios": "Horario público", "reserva": "Enlace de reservas"}
VACIO = {"servicios": [], "horarios": [], "reserva": ""}
def _json(d):
    return json.dumps(d, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _huella(d):
    return hashlib.sha256(_json(d).encode()).hexdigest()


def _leer(bid):
    r = db.q("SELECT estado FROM impacto_ficha WHERE business_id=?", (bid,))
    return json.loads(r[0]["estado"]) if r else {}


def _guardar(conn, bid, estado):
    conn.execute("INSERT INTO impacto_ficha VALUES(?,?) ON CONFLICT(business_id) DO UPDATE SET estado=excluded.estado", (bid, _json(estado)))


def _hechos(f):
    if not completar.fuente_verificada(f):
        return VACIO.copy()
    u = completar.url_publica(f.get("reserva"))
    return {"servicios": f.get("servicios") or [], "horarios": f.get("horarios") or [],
            "reserva": u if f.get("estado_reserva") == "online" and u and u.startswith("https://") else ""}


def _sitio(bid):
    from . import sitebuilder
    return sitebuilder.get_site(bid)


def guardar_ficha(bid, nueva):
    """Estado y ficha se guardan juntos. Nada modifica los borradores en este paso."""
    from . import sitebuilder
    with db.LOCK, closing(db._c()) as conn, conn:
        anterior = _hechos(completar.leer(bid))
        destino = _hechos(nueva)
        if anterior != destino:
            st = _leer(bid)
            bases = st.setdefault("bases", {})
            site = _sitio(bid)
            tipos = {r["tipo"] for r in db.q("SELECT DISTINCT tipo FROM creatividades WHERE business_id=?", (bid,))}
            row = db.q("SELECT active FROM assistants WHERE business_id=?", (bid,))
            for grupo in GRUPOS:
                existe = (bool(site) if grupo == "web" else bool(site or row) if grupo == "asistente" else grupo in tipos)
                if existe:
                    bases.setdefault(grupo, anterior)
            if site and "asistente" in bases:
                c = site["content"]
                anteriores_sim = st.setdefault("sim_antes", {})
                for k, valor in (("servicios", c.get("services", [])), ("horarios", c.get("contact", {}).get("horarios_publicos", []))):
                    if anterior[k] != destino[k] and bases["asistente"][k] == anterior[k]:
                        anteriores_sim[k] = valor
            if row and row[0]["active"] and "real" not in st:
                c = site["content"] if site else {}
                st["real"] = {"servicios": sitebuilder.servicios_publicos(c), "horarios": c.get("contact", {}).get("horarios_publicos", []),
                              "reserva": anterior["reserva"]}
            if bases:
                _guardar(conn, bid, st)
        conn.execute("INSERT OR REPLACE INTO ficha_publica(business_id,data) VALUES(?,?)", (bid, _json(nueva)))


def _servicios_lineas(lineas):
    # Se conserva la frase comprobada. No se interpreta un número como precio/duración.
    return [{"name": t, "price": 0, "minutes": 30, "estado": "registrado",
             "precio_confirmado": False, "duracion_confirmada": False} for t in lineas]


def _web(site, antes, ahora):
    from copy import deepcopy
    from . import sitebuilder
    c = deepcopy(site["content"])
    revisar = []
    mod = []
    if antes["horarios"] != ahora["horarios"]:
        v = c["contact"].get("horarios_publicos", [])
        if v == antes["horarios"]:
            c["contact"]["horarios_publicos"] = ahora["horarios"]
            if v != ahora["horarios"]:
                mod.append("Horario público")
        elif v != ahora["horarios"]:
            revisar.append("Horario personalizado en la web")
    if antes["servicios"] != ahora["servicios"]:
        s = c.get("services", [])
        nombres = [x["name"] for x in sitebuilder.servicios_publicos(c)]
        intacto = not any(x.get("estado") not in {"registrado", "ejemplo"} or x.get("precio_confirmado")
                          or x.get("duracion_confirmada") for x in s)
        if intacto and (nombres == antes["servicios"] or not s):
            c["services"] = _servicios_lineas(ahora["servicios"])
            mod.append("Servicios de la ficha")
        elif nombres != ahora["servicios"]:
            revisar.append("Servicios, precios o duraciones ya editados en la web")
    if antes["reserva"] != ahora["reserva"]:
        mod.append("Revisar el enlace de reservas antes de volver a exportar")
    return c, mod, revisar


def _lineas(f):
    return [t[:60] for t in f["servicios"][:3]]


def _cta(f):
    return ("Reserva online", "Reservar") if f["reserva"] else ("Conoce el negocio", "Más información")


def _creativo(r, antes, ahora):
    from . import publicidad, video
    d = json.loads(r["data"])
    acciones, manual = [], []

    def op(obj, k, viejo, nuevo, titulo):
        if viejo == nuevo:
            return
        if obj.get(k) == viejo:
            obj[k] = nuevo
            acciones.append(titulo)
        elif obj.get(k) != nuevo:
            manual.append(titulo + " personalizado")

    if r["tipo"] == "cartel":
        op(d, "puntos", _lineas(antes), _lineas(ahora), "Lista de servicios")
        for k, x, y in zip(("subtitulo", "cta"), _cta(antes), _cta(ahora)):
            op(d, k, x, y, "Texto de reservas")
        if antes["horarios"] != ahora["horarios"]:
            manual.append("Comprueba si escribiste el horario en el cartel")
        if acciones:
            d = publicidad._validar(r["business_id"], d)
    else:
        def texto(f, k, defecto):
            return " · ".join(f[k])[:160] or defecto
        esc = d.get("escenas", [])
        if len(esc) == 5:
            if esc[1].get("titulo") == "Servicios":
                op(esc[1], "texto", texto(antes, "servicios", "Consulta los servicios"),
                   texto(ahora, "servicios", "Consulta los servicios"), "Escena de servicios")
            elif antes["servicios"] != ahora["servicios"]:
                manual.append("Escena de servicios cambiada")
            if esc[3].get("titulo") in ("Horario", "Información"):
                op(esc[3], "texto", texto(antes, "horarios", ""), texto(ahora, "horarios", ""), "Escena de horario")
                op(esc[3], "titulo", "Horario" if antes["horarios"] else "Información",
                   "Horario" if ahora["horarios"] else "Información", "Título de horario")
            elif antes["horarios"] != ahora["horarios"]:
                manual.append("Escena de horario cambiada")
            if esc[4].get("cta"):
                op(esc[4], "titulo", "Reserva tu cita" if antes["reserva"] else "Más información",
                   "Reserva tu cita" if ahora["reserva"] else "Más información", "Llamada a la acción")
                op(esc[4], "texto", "Reserva online" if antes["reserva"] else "",
                   "Reserva online" if ahora["reserva"] else "", "Texto de reservas")
            elif antes["reserva"] != ahora["reserva"]:
                manual.append("Escena de reservas cambiada")
        else:
            manual.append("Guion reordenado o con escenas personalizadas")
        if acciones:
            d = video._validar(r["business_id"], d)
    if antes["reserva"] != ahora["reserva"] and not any("reserva" in x.lower() for x in acciones + manual):
        manual.append("Comprueba si el borrador menciona el enlace anterior")
    return d, list(dict.fromkeys(acciones)), list(dict.fromkeys(manual))


def _plan(bid):
    from . import sitebuilder
    if not db.q("SELECT id FROM businesses WHERE id=?", (bid,)):
        raise LookupError("Negocio no encontrado.")
    st = _leer(bid)
    hechos = _hechos(completar.leer(bid))
    site = _sitio(bid)
    filas = db.q("SELECT * FROM creatividades WHERE business_id=? AND tipo IN ('cartel','video') ORDER BY id", (bid,))
    grupos, trabajos, firmas = [], {}, []
    for grupo, antes in st.get("bases", {}).items():
        if grupo not in GRUPOS:
            continue
        dif = [{"campo": CAMPOS[k], "antes": antes[k], "ahora": hechos[k]} for k in CAMPOS if antes[k] != hechos[k]]
        if not dif:
            continue
        piezas, cambios = [], []
        if grupo == "web" and site:
            d, usar, manual = _web(site, antes, hechos)
            piezas.append({"nombre": "Web v%d" % site["version"], "cambios": usar, "manual": manual})
            cambios.append(("web", bid, d, site))
            firmas.append(site)
        elif grupo in ("cartel", "video"):
            for r in filas:
                if r["tipo"] != grupo:
                    continue
                try:
                    d, usar, manual = _creativo(r, antes, hechos)
                except (KeyError, TypeError, ValueError):
                    d, usar, manual = None, [], ["Este borrador requiere revisión manual"]
                piezas.append({"nombre": r["nombre"], "cambios": usar, "manual": manual})
                if usar:
                    cambios.append(("creativo", r["id"], d, r))
                firmas.append(r)
        elif grupo == "asistente":
            a = db.q("SELECT config,active FROM assistants WHERE business_id=?", (bid,))
            usar = [x["campo"] + " en respuestas de prueba" for x in dif]
            manual = ["Las preguntas frecuentes editadas se conservan; revisa si mencionan datos antiguos"] if a else []
            piezas.append({"nombre": "Asistente de prueba", "cambios": usar, "manual": manual})
            cambios.append(("asistente", bid, hechos, None))
            firmas.append(a)
        if piezas:
            grupos.append({"id": grupo, "nombre": GRUPOS[grupo], "datos": dif, "piezas": piezas})
            trabajos[grupo] = cambios
    firma = _huella({"negocio": bid, "estado": st, "hechos": hechos, "artefactos": firmas, "grupos": grupos})
    return {"grupos": grupos, "firma": firma, "real_sin_cambios": bool(st.get("real"))}, trabajos, st, hechos


def vista(bid):
    with db.LOCK:
        return _plan(bid)[0]


def aplicar(bid, entrada):
    with db.LOCK, closing(db._c()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        p, trabajos, st, hechos = _plan(bid)
        ids = entrada.get("grupos")
        if entrada.get("confirmar") is not True:
            raise ValueError("Revisa la propuesta y confirma los cambios de borrador.")
        if entrada.get("firma") != p["firma"]:
            raise ValueError("Cambió la ficha o alguno de los borradores. Abre otra vez Actualizar afectados.")
        if not isinstance(ids, list) or not ids or not all(isinstance(x, str) and x in trabajos for x in ids):
            raise ValueError("Selecciona al menos un borrador de la propuesta vigente.")
        seleccion = set(ids)
        if any(z["manual"] for g in p["grupos"] if g["id"] in seleccion for z in g["piezas"]) and entrada.get("conservar_manual") is not True:
            raise ValueError("Confirma que quieres conservar los textos manuales y revisarlos aparte.")
        total = {"web": 0, "creativos": 0, "asistente": 0}
        for grupo in dict.fromkeys(ids):
            for tipo, ident, nuevo, original in trabajos[grupo]:
                if tipo == "web":
                    if nuevo != original["content"]:
                        ver = original["version"] + 1
                        data = _json(nuevo)
                        conn.execute("UPDATE sites SET content=?,version=? WHERE business_id=?", (data, ver, bid))
                        conn.execute("INSERT INTO site_versions(business_id,version,content,note) VALUES(?,?,?,?)",
                                     (bid, ver, data, "Actualización aprobada desde la ficha"))
                        total["web"] += 1
                    conn.execute("DELETE FROM site_export_reviews WHERE business_id=?", (bid,))
                elif tipo == "creativo":
                    conn.execute("INSERT INTO impacto_historial(business_id,grupo,respaldo) VALUES(?,?,?)",
                                 (bid, grupo, _json(original)))
                    conn.execute("UPDATE creatividades SET data=?,updated=CURRENT_TIMESTAMP WHERE id=? AND business_id=?",
                                 (_json(nuevo), ident, bid))
                    total["creativos"] += 1
                else:
                    sim = st.setdefault("simulador", {})
                    antes = st["bases"][grupo]
                    for k in CAMPOS:
                        if antes[k] != hechos[k]:
                            sim[k] = nuevo[k]
                    total["asistente"] += 1
            apartado = next(g for g in p["grupos"] if g["id"] == grupo)
            pendientes = [z["nombre"] + ": " + "; ".join(z["manual"]) for z in apartado["piezas"] if z["manual"]]
            if pendientes:
                nota = "Actualizar afectados: se conservaron tus ediciones. Revisión manual pendiente en " + apartado["nombre"] + ":\n- " + "\n- ".join(pendientes)
                conn.execute("INSERT INTO notes(business_id,kind,text) VALUES(?, 'nota', ?)", (bid, nota[:2200]))
            st["bases"][grupo] = hechos
        _guardar(conn, bid, st)
    return total


def contexto_asistente(bid, real):
    st = _leer(bid)
    p = st.get("real" if real else "simulador", {}).copy()
    if real and p and p.get("reserva") != _hechos(completar.leer(bid))["reserva"]:
        # No se manda al cliente un enlace antiguo o recién cambiado sin activación expresa.
        p["reserva"] = ""
    if not real:
        if "servicios" in p:
            p["servicios"] = _servicios_lineas(p["servicios"])
        hechos = _hechos(completar.leer(bid))
        base = st.get("bases", {}).get("asistente", hechos)
        for k, antes in st.get("sim_antes", {}).items():
            if k not in p and base[k] != hechos[k]:
                p[k] = antes
    return p


def liberar_real(bid):
    """Lo llama únicamente la activación ya existente, tras controles del canal."""
    with db.LOCK, closing(db._c()) as c, c:
        st = _leer(bid)
        if "real" in st:
            st.pop("real")
            _guardar(c, bid, st)
