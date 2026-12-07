"""Abrir una búsqueda oficial y registrar por separado la sucursal confirmada."""


def registrar(route, Raw, need):
    @route("GET", r"/api/businesses/(\d+)/google-ficha")
    def r_google_ficha_estado(g, qs, b):
        from . import google_ficha
        return 200, google_ficha.estado(int(g[0]))

    @route("POST", r"/api/businesses/(\d+)/google-ficha")
    def r_google_ficha_guardar(g, qs, b):
        from . import google_ficha
        return 200, google_ficha.guardar(int(g[0]), b)
