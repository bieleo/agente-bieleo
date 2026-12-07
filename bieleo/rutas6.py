"""Herramientas creativas y consola manual, aislada de los agentes."""
def registrar(route, Raw, need):
    @route("GET", "/api/creativo/ffmpeg")
    def r_ff_estado(g, qs, b):
        from . import ffmpeg_gratis
        return 200, ffmpeg_gratis.estado()

    @route("POST", "/api/creativo/ffmpeg")
    def r_ff_procesar(g, qs, b):
        from . import ffmpeg_gratis
        return 200, ffmpeg_gratis.procesar(b)

    @route("POST", "/api/creativo/openverse")
    def r_openverse(g, qs, b):
        from . import openverse_gratis
        try:
            return 200, openverse_gratis.buscar(b.get("consulta"))
        except openverse_gratis.ErrorOpenverse as e:
            return 422, {"error": str(e)}

    @route("POST", "/api/creativo/8b")
    def r_ocho(g, qs, b):
        from . import ocho_b
        return 200, ocho_b.generar(b)

    @route("GET", "/api/privado/modelo-manual")
    def r_manual_estado(g, qs, b):
        from . import tokens_privados
        return 200, tokens_privados.estado()

    @route("PUT", "/api/privado/modelo-manual")
    def r_manual_config(g, qs, b):
        from . import tokens_privados
        return 200, tokens_privados.configurar(b)

    @route("POST", "/api/privado/modelo-manual/preparar")
    def r_manual_preparar(g, qs, b):
        from . import tokens_privados
        return 200, tokens_privados.preparar(b)

    @route("POST", "/api/privado/modelo-manual/ejecutar")
    def r_manual_ejecutar(g, qs, b):
        from . import tokens_privados
        return 200, tokens_privados.ejecutar(b)
