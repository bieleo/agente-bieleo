"""Rutas: fuentes del radar (censo de la Diputació, Foursquare) y estado de todas las fuentes."""
from . import barrios, censo, completar, db, diba, foursquare, fuentes, oportunidades, overture, radar


def registrar(route, Raw, need):
    @route("GET", "/api/radar/fuentes")
    def r_fuentes(g, qs, b):
        return 200, {"osm": True, "censo": {"filas": censo.estado()["filas"], "anio": censo.estado()["anio"]},
                     "diba": {"filas": diba.estado()["filas"], "fecha": diba.estado()["fecha"], "municipios": diba.municipios()},
                     "overture": overture.estado(), "fsq": foursquare.estado(), "propias": fuentes.listar()}

    @route("GET", "/api/overture")
    def r_overture(g, qs, b):
        return 200, overture.estado()

    @route("POST", "/api/overture/importar")
    def r_overture_importar(g, qs, b):
        return 200, {"filas": overture.importar(b.get("archivo", ""))}

    @route("POST", "/api/ficha-publica/revisar")
    def r_revisar(g, qs, b):
        result = completar.revisar(b.get("url"))
        return (422 if result.get("error") else 200), result

    @route("GET", r"/api/businesses/(\d+)/ficha-publica")
    def r_publica(g, qs, b):
        bid = int(g[0])
        need(bid)
        return 200, completar.leer(bid)

    @route("PUT", r"/api/businesses/(\d+)/ficha-publica")
    def r_publica_guardar(g, qs, b):
        bid = int(g[0])
        need(bid)
        return 200, completar.guardar(bid, b)

    @route("POST", "/api/radar/revisar-oportunidades")
    def r_revisar_oportunidades(g, qs, b):
        return 200, {"resultados": oportunidades.revisar(b.get("items"))}

    @route("POST", "/api/radar/clasificar")
    def r_clasificar(g, qs, b):
        items = b.get("items")
        if not isinstance(items, list) or len(items) > 2500 or any(not isinstance(it, dict) for it in items):
            raise ValueError("Lista de fichas no válida.")
        rows = [{"osm_ref": str(it.get("osm_ref") or ""), "web_url": str(it.get("web_url") or ""),
                 "guardado": it.get("guardado") if isinstance(it.get("guardado"), int) else None} for it in items]
        return 200, {"resultados": [{"osm_ref": r["osm_ref"], "oportunidad": r["oportunidad"]} for r in oportunidades.aplicar(rows)]}

    @route("GET", "/api/diba")
    def r_diba(g, qs, b):
        return 200, dict(diba.estado(), municipios=diba.municipios())

    @route("GET", "/api/diba/cabeceras")
    def r_diba_cab(g, qs, b):
        return 200, diba.cabeceras((qs.get("archivo") or [""])[0])

    @route("POST", "/api/diba/importar")
    def r_diba_imp(g, qs, b):
        return 200, {"filas": diba.importar(b.get("archivo", ""), b.get("mapa") or {})}

    @route("GET", "/api/foursquare")
    def r_fsq(g, qs, b):
        return 200, foursquare.estado()

    @route("POST", "/api/foursquare")
    def r_fsq_set(g, qs, b):
        foursquare.guardar_config(b)
        return 200, foursquare.estado()

    @route("POST", "/api/foursquare/probar")
    def r_fsq_test(g, qs, b):
        try:
            return 200, {"mensaje": foursquare.probar(), "estado": foursquare.estado()}
        except radar.RadarError as e:
            return 502, {"error": str(e)}
