"""Rutas de la API: chat con agentes, pantalla de cada agente, IAs y fuentes que añades tú, carteles y vídeos."""
from . import agents, chat, censo, db, fuentes, llm, publicidad, radar, secretos, video


def registrar(route, Raw, need):
    # ----- chat -----
    @route("POST", r"/api/chat/(\w+)")
    def r_chat(g, qs, b):
        return 200, chat.hablar(g[0], b.get("texto", ""), int(b["bid"]) if b.get("bid") else None)

    @route("GET", r"/api/chat/(\w+)")
    def r_chat_h(g, qs, b):
        return 200, chat.historial(g[0])

    @route("DELETE", r"/api/chat/(\w+)")
    def r_chat_del(g, qs, b):
        chat.limpiar(g[0])
        return 200, {}

    # ----- pantalla de un agente -----
    @route("GET", r"/api/agente/(\w+)")
    def r_agente(g, qs, b):
        k = g[0]
        if k == chat.COORD:
            base = {"key": k, "name": "Coordinador", "job": agents.COORDINATOR["job"], "state": "libre", "phase": 1, "active": True, "settings": "Entiende tus órdenes y las reparte.",
                    "tools": [{"nombre": a["ejemplo"].split(" · ")[0], "descripcion": "", "coste": "—"} for a in chat.ACCIONES if a["ejemplo"]], "learnings": [], "log": [], "tasks": []}
        else:
            ov = [a for a in agents.overview()["agents"] if a["key"] == k]
            if not ov:
                return 404, {"error": "Agente no encontrado."}
            base = ov[0]
        base["instrucciones"] = llm.instrucciones(k)
        base["ia"] = llm.get_cfg(k)
        base["ia_para"] = llm.AGENTES_IA[k][1]
        base["puede_ia"] = k in llm.AGENTES_IA
        return 200, base

    @route("POST", r"/api/agente/(\w+)/instrucciones")
    def r_instr(g, qs, b):
        llm.set_instrucciones(g[0], b.get("texto", ""))
        return 200, {}

    # ----- IAs que añades tú -----
    @route("GET", "/api/ia")
    def r_ia(g, qs, b):
        return 200, {"conexiones": llm.conexiones(), "nube_permitida": db.get_setting("allow_cloud") == "1",
                     "asignadas": {a: llm.get_cfg(a).get("conexion", "") for a in llm.AGENTES_IA}}

    @route("POST", "/api/ia")
    def r_ia_add(g, qs, b):
        return 200, llm.add_conexion(b)

    @route("DELETE", r"/api/ia/(\w+)")
    def r_ia_del(g, qs, b):
        llm.del_conexion(g[0])
        return 200, {}

    @route("POST", r"/api/ia-asignar/(\w+)")
    def r_ia_asig(g, qs, b):
        llm.asignar(g[0], b.get("conexion", ""), b.get("modelo", ""))
        return 200, {}

    # ----- fuentes de negocios que añades tú -----
    @route("GET", "/api/fuentes")
    def r_f(g, qs, b):
        return 200, {"fuentes": fuentes.listar(), "archivos": fuentes.archivos_csv(), "carpeta": str(fuentes.carpeta())}

    @route("POST", "/api/fuentes/pegar")
    def r_f_pegar(g, qs, b):
        return 200, {"id": fuentes.crear_pegar(str(b.get("nombre", "")).strip() or "Mi lista", b.get("texto", ""))}

    @route("GET", "/api/fuentes/cabeceras")
    def r_f_cab(g, qs, b):
        return 200, fuentes.cabeceras_csv((qs.get("archivo") or [""])[0])

    @route("POST", "/api/fuentes/csv")
    def r_f_csv(g, qs, b):
        return 200, {"id": fuentes.crear_csv(str(b.get("nombre", "")).strip() or "Mi CSV", b.get("archivo", ""), b.get("mapa") or {})}

    @route("POST", "/api/fuentes/json")
    def r_f_json(g, qs, b):
        return 200, {"id": fuentes.crear_json(str(b.get("nombre", "")).strip() or "Mi API", b)}

    @route("DELETE", r"/api/fuentes/(\d+)")
    def r_f_del(g, qs, b):
        fuentes.borrar(int(g[0]))
        return 200, {}

    @route("POST", r"/api/fuentes/(\d+)/probar")
    def r_f_test(g, qs, b):
        try:
            r = fuentes.buscar(int(g[0]), b.get("zona", ""), b.get("actividad", "Peluquería"))
        except (radar.RadarError, ValueError) as e:
            return 502, {"error": str(e)}
        return 200, {"total": len(r), "ejemplos": [{"name": x["name"], "address": x["address"], "phone": x["phone"]} for x in r[:5]]}

    # ----- carteles y vídeos -----
    @route("GET", r"/api/businesses/(\d+)/creatividades")
    def r_c_list(g, qs, b):
        return 200, publicidad.listar(int(g[0]))

    @route("POST", r"/api/businesses/(\d+)/creatividades")
    def r_c_new(g, qs, b):
        bid = int(g[0])
        need(bid)
        nuevo = video.crear if b.get("tipo") == "video" else publicidad.crear
        return 200, {"id": nuevo(bid, b.get("formato", ""), b.get("nombre", ""))}

    @route("GET", r"/api/creatividades/(\d+)")
    def r_c_get(g, qs, b):
        r = publicidad.get(int(g[0]))
        r["imagenes"] = publicidad.imagenes_disponibles(r["business_id"])
        r["formatos"] = {k: v[0] for k, v in publicidad.FORMATOS.items()} if r["tipo"] == "cartel" else {k: publicidad.FORMATOS[k][0] for k in video.FORMATOS}
        if r["tipo"] == "video":
            r["info"] = video.info(int(g[0]))
        return 200, r

    @route("PATCH", r"/api/creatividades/(\d+)")
    def r_c_patch(g, qs, b):
        r = publicidad.get(int(g[0]))
        return 200, (video.actualizar if r["tipo"] == "video" else publicidad.actualizar)(int(g[0]), b.get("cambios") or {})

    @route("POST", r"/api/creatividades/(\d+)/duplicar")
    def r_c_dup(g, qs, b):
        return 200, {"id": publicidad.duplicar(int(g[0]))}

    @route("DELETE", r"/api/creatividades/(\d+)")
    def r_c_del(g, qs, b):
        if qs.get("confirm") != ["1"]:
            return 400, {"error": "Falta la confirmación."}
        publicidad.borrar(int(g[0]))
        return 200, {}

    @route("GET", r"/api/businesses/(\d+)/sugerencias-cartel")
    def r_c_sug(g, qs, b):
        return 200, publicidad.sugerir(int(g[0]))

    @route("GET", r"/api/creatividades/(\d+)/svg")
    def r_c_svg(g, qs, b):
        svg = publicidad.render_id(int(g[0])).encode()
        h = {"Content-Disposition": "attachment; filename=cartel-%s.svg" % g[0]} if qs.get("descarga") else {}
        return Raw(svg, "image/svg+xml", headers=h)

    @route("GET", r"/api/creatividades/(\d+)/escena/(\d+)\.svg")
    def r_c_escena(g, qs, b):
        return Raw(video.escena_svg(int(g[0]), int(g[1])).encode(), "image/svg+xml")
