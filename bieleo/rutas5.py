"""Radar: flujo desde la revisión a la demo privada."""
from . import revisiones


def registrar(route, Raw, need):
    @route("GET", "/api/radar/revisiones")
    def r_revisiones(g, qs, b):
        return 200, revisiones.estado()

    @route("POST", "/api/radar/revisiones")
    def r_iniciar(g, qs, b):
        return 202, revisiones.iniciar(b.get("items"), buscar_pendientes=b.get("buscar_pendientes") is True)

    @route("POST", r"/api/radar/revisiones/(pausar|reanudar|cerrar)")
    def r_lote_mandar(g, qs, b):
        return 200, revisiones.mandar(g[0])

    @route("GET", r"/api/businesses/(\d+)/recomendacion")
    def r_recomendacion(g, qs, b):
        from . import recomendaciones
        bid = int(g[0])
        need(bid)
        return 200, recomendaciones.leer(bid)

    @route("PUT", r"/api/businesses/(\d+)/recomendacion")
    def r_guardar_recomendacion(g, qs, b):
        from . import recomendaciones
        bid = int(g[0])
        need(bid)
        return 200, recomendaciones.guardar(bid, b.get("texto"))

    @route("GET", r"/api/businesses/(\d+)/demo")
    def r_demo(g, qs, b):
        from . import demo_privada
        bid = int(g[0])
        need(bid)
        return 200, demo_privada.leer(bid)

    @route("POST", r"/api/businesses/(\d+)/demo")
    def r_preparar(g, qs, b):
        from . import demo_privada
        bid = int(g[0])
        need(bid)
        return 200, demo_privada.preparar(bid)

    @route("PUT", r"/api/businesses/(\d+)/demo")
    def r_guardar(g, qs, b):
        from . import demo_privada
        bid = int(g[0])
        need(bid)
        return 200, demo_privada.guardar(bid, b)

    @route("GET", r"/api/businesses/(\d+)/demo/(vista|exportar)")
    def r_ver(g, qs, b):
        from . import demo_privada
        bid = int(g[0])
        need(bid)
        page = demo_privada.render(bid)
        if not page:
            return 404, {"error": "Aún no se ha preparado una demo."}
        headers = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow",
                   "Content-Security-Policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'"}
        if g[1] == "exportar":
            headers["Content-Disposition"] = "attachment; filename=demo-bieleo-%d.html" % bid
        return Raw(page.encode("utf-8"), "text/html; charset=utf-8", headers=headers)
