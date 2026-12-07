"""Rutas de la API de las fases 2-3: IA, Google Calendar, WhatsApp, asistente y contratos."""
from . import asistente, booking, contratos, db, gcal, llm, secretos, whatsapp


def llm_estado():
    return {"agentes": {a: dict(llm.get_cfg(a), recomendado=m, para=p, clave_guardada=secretos.existe("llm_" + a)) for a, (m, p) in llm.AGENTES_IA.items()},
            "nube_permitida": db.get_setting("allow_cloud") == "1"}


def registrar(route, Raw, need):
    @route("GET", "/api/llm")
    def r_llm(g, qs, b):
        return 200, llm_estado()

    @route("POST", r"/api/llm/(\w+)")
    def r_llm_set(g, qs, b):
        llm.set_cfg(g[0], b)
        return 200, llm_estado()

    @route("POST", "/api/llm-nube")
    def r_llm_cloud(g, qs, b):
        db.set_setting("allow_cloud", "1" if b.get("permitir") else "")
        return 200, llm_estado()

    @route("GET", "/api/llm-modelos")
    def r_llm_models(g, qs, b):
        try:
            return 200, {"modelos": llm.modelos_ollama()}
        except llm.LLMError as e:
            return 502, {"error": str(e)}

    @route("POST", r"/api/llm-probar/(\w+)")
    def r_llm_test(g, qs, b):
        try:
            return 200, {"respuesta": llm.probar(g[0])}
        except llm.LLMError as e:
            return 502, {"error": str(e)}

    @route("GET", "/api/google")
    def r_g(g, qs, b):
        return 200, gcal.estado()

    @route("POST", "/api/google/cliente")
    def r_g_cli(g, qs, b):
        gcal.guardar_cliente(b.get("json", ""))
        return 200, gcal.estado()

    @route("POST", "/api/google/conectar")
    def r_g_con(g, qs, b):
        try:
            return 200, {"url": gcal.conectar_url()}
        except gcal.GoogleError as e:
            return 400, {"error": str(e)}

    @route("POST", "/api/google/desconectar")
    def r_g_des(g, qs, b):
        gcal.desconectar()
        return 200, gcal.estado()

    @route("GET", "/oauth/callback")
    def r_g_cb(g, qs, b):
        try:
            if qs.get("error"):
                raise gcal.GoogleError("Google devolvió: %s" % qs["error"][0])
            gcal.callback((qs.get("code") or [""])[0], (qs.get("state") or [""])[0])
            msg, ok = "Google Calendar conectado. Ya puedes cerrar esta pestaña y volver a Agente Bieleo.", True
        except (gcal.GoogleError, ConnectionError) as e:
            msg, ok = str(e), False
        html = "<meta charset=utf-8><body style='font-family:sans-serif;padding:2rem'><h2>%s</h2><p>%s</p>" % ("Conectado" if ok else "No se pudo conectar", msg)
        return Raw(html.encode(), "text/html; charset=utf-8")

    @route("GET", r"/api/businesses/(\d+)/agenda")
    def r_ag(g, qs, b):
        bid = int(g[0])
        return 200, {"modo": booking.mode_for(bid), "calendario": bool(gcal.calendario_negocio(bid)), "google": gcal.estado()}

    @route("POST", r"/api/businesses/(\d+)/agenda")
    def r_ag_set(g, qs, b):
        bid = int(g[0])
        need(bid)
        try:
            if b.get("accion") == "crear":
                gcal.crear_calendario(bid)
            elif b.get("accion") == "simulada":
                gcal.usar_simulada(bid)
            elif b.get("accion") == "probar":
                return 200, {"mensaje": gcal.probar(bid)}
        except (gcal.GoogleError, ConnectionError, KeyError) as e:
            return 502, {"error": str(e)}
        return 200, {"modo": booking.mode_for(bid)}

    @route("GET", "/api/whatsapp")
    def r_wa(g, qs, b):
        return 200, whatsapp.estado()

    @route("POST", "/api/whatsapp")
    def r_wa_set(g, qs, b):
        whatsapp.guardar_config(b)
        return 200, whatsapp.estado()

    @route("POST", r"/api/businesses/(\d+)/whatsapp")
    def r_wa_vin(g, qs, b):
        need(int(g[0]))
        whatsapp.vincular(int(g[0]), b.get("phone_id", ""))
        return 200, {}

    @route("GET", r"/api/businesses/(\d+)/asistente")
    def r_as(g, qs, b):
        bid = int(g[0])
        return 200, {"config": asistente.get_config(bid), "conversaciones": asistente.conversaciones(bid),
                     "wa_vinculado": db.get_setting("wa_phone_%d" % bid), "wa_listo": whatsapp.configurado(bid)}

    @route("PUT", r"/api/businesses/(\d+)/asistente")
    def r_as_set(g, qs, b):
        need(int(g[0]))
        asistente.save_config(int(g[0]), b)
        return 200, {}

    @route("POST", r"/api/businesses/(\d+)/asistente/mensaje")
    def r_as_msg(g, qs, b):
        need(int(g[0]))
        return 200, asistente.responder(int(g[0]), str(b.get("texto", ""))[:500], "simulador", "prueba", b.get("conv"), prueba=True)

    @route("POST", r"/api/businesses/(\d+)/asistente/reiniciar")
    def r_as_rst(g, qs, b):
        asistente.reiniciar_simulador(int(g[0]))
        return 200, {}

    @route("POST", r"/api/businesses/(\d+)/asistente/calidad")
    def r_as_cal(g, qs, b):
        return 200, asistente.calidad(int(g[0]))

    @route("POST", r"/api/businesses/(\d+)/asistente/activar")
    def r_as_act(g, qs, b):
        asistente.activar(int(g[0]))
        return 200, {}

    @route("POST", r"/api/businesses/(\d+)/asistente/detener")
    def r_as_stop(g, qs, b):
        asistente.detener(int(g[0]))
        return 200, {}

    @route("GET", r"/api/businesses/(\d+)/asistente/conversaciones/(\d+)")
    def r_as_conv(g, qs, b):
        return 200, asistente.mensajes(int(g[0]), int(g[1]))

    @route("POST", r"/api/businesses/(\d+)/asistente/conversaciones/(\d+)/cerrar")
    def r_as_close(g, qs, b):
        asistente.cerrar(int(g[0]), int(g[1]))
        return 200, {}

    @route("DELETE", r"/api/businesses/(\d+)/asistente/conversaciones")
    def r_as_del(g, qs, b):
        if qs.get("confirm") != ["1"]:
            return 400, {"error": "Falta la confirmación."}
        asistente.borrar_conversaciones(int(g[0]))
        return 200, {}

    @route("GET", "/api/proveedor")
    def r_prov(g, qs, b):
        return 200, contratos.proveedor()

    @route("POST", "/api/proveedor")
    def r_prov_set(g, qs, b):
        contratos.guardar_proveedor(b)
        return 200, {}

    @route("GET", r"/api/businesses/(\d+)/contratos")
    def r_ct_list(g, qs, b):
        return 200, contratos.archivos(int(g[0]))

    @route("POST", r"/api/businesses/(\d+)/contrato")
    def r_ct(g, qs, b):
        need(int(g[0]))
        return 200, {"nombre": contratos.generar(int(g[0]), b)[0]}

    @route("GET", r"/api/businesses/(\d+)/contrato/([\w.-]+\.docx)")
    def r_ct_get(g, qs, b):
        return Raw(contratos.leer(int(g[0]), g[1]), "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                   headers={"Content-Disposition": "attachment; filename=%s" % g[1]})
