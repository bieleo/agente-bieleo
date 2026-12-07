"""Verificación asistida del Radar y exportación revisada."""
def registrar(route, Raw, need):
    @route("GET", "/api/radar/web-candidatas/config")
    def r_estado(g, qs, b):
        from . import web_candidatas
        return 200, web_candidatas.estado()

    @route("PUT", "/api/radar/web-candidatas/config")
    def r_cfg(g, qs, b):
        from . import web_candidatas
        return 200, web_candidatas.configurar(b)

    @route("POST", "/api/radar/web-candidatas")
    def r_buscar(g, qs, b):
        from . import web_candidatas
        return 200, web_candidatas.buscar(b.get("nombre"), b.get("direccion"))

    @route("GET", r"/api/businesses/(\d+)/exportacion")
    def r_export_estado(g, qs, b):
        from . import sitebuilder
        bid = int(g[0]); need(bid)
        return 200, sitebuilder.estado_exportacion(bid)

    @route("POST", r"/api/businesses/(\d+)/exportacion")
    def r_export_confirmar(g, qs, b):
        from . import sitebuilder
        bid = int(g[0]); need(bid)
        return 200, sitebuilder.confirmar_exportacion(bid,b)
