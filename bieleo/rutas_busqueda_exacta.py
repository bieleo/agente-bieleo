"""Consulta puntual sin importar automáticamente ningún negocio."""


def registrar(route, Raw, need):
    @route("POST", "/api/radar/negocio-exacto")
    def r_busqueda_exacta(g, qs, b):
        from . import busqueda_exacta
        return 200, busqueda_exacta.buscar(b.get("nombre"), b.get("direccion"), b.get("actividad"), b.get("zona"), b.get("centro"))
