import io
import json
from unittest.mock import patch

from bieleo import db, overture, radar, sectores
from tests.test_fase3 import Base


CAB = "id_overture,nombre,categoria,categoria_detallada,direccion,municipio,latitud,longitud,edicion_overture,estado_actividad,web\n"


def local(id, nombre, detalle="hair_salon", grupo="personal_or_beauty_service", lat=41.4, lon=2.17, direccion="", web=""):
    return f"{id},{nombre},{grupo},{detalle},{direccion},Barcelona,{lat},{lon},2026-11-18.0,open,{web}\n"


class RadarCobertura(Base):
    def test_overture_sin_recorte_y_paginacion_despues_de_dedup(self):
        csv = CAB + "".join(local(f"id-{i}", f"Pelu {i:04d}") for i in range(620))
        csv += local("duplicada", "Pelu 0001")
        self.assertEqual(overture._leer(io.StringIO(csv)), 621)
        with patch.object(radar, "geocode", side_effect=AssertionError("fuente local sin geocodificar")):
            r = radar.search("", "Peluquería", ("overture",), pagina=1, por_pagina=100)
        self.assertEqual((r["total"], len(r["resultados"]), r["paginacion"]["paginas"]), (620, 100, 7))
        self.assertEqual(r["cobertura"][0]["coincidencias"], 621)
        self.assertEqual(r["cobertura"][0]["estado"], "ok")
        rid = r["paginacion"]["busqueda_id"]
        with patch.object(overture, "buscar", side_effect=AssertionError("no repite proveedor entre páginas")):
            ult = radar.pagina_radar(rid, 7, 100, filtros={"orden": "nombre"})
            filt = radar.pagina_radar(rid, 1, 100, filtros={"texto": "0619"})
        self.assertEqual(len(ult["resultados"]), 20)
        self.assertFalse(ult["paginacion"]["tiene_siguiente"])
        self.assertEqual((filt["total"], filt["paginacion"]["total"]), (620, 1))
        self.assertEqual(filt["resultados"][0]["name"], "Pelu 0619")

    def test_filtro_prioridad_revisa_datos_guardados_incluso_en_snapshot(self):
        overture._leer(io.StringIO(CAB + local("uno", "Club Nube") + local("dos", "Salón Bruma")))
        r = radar.search("", "Peluquería", ("overture",), pagina=1, por_pagina=1)
        self.assertEqual(r["resultados"][0]["name"], "Club Nube")
        db.add_business({"name": "Salón Bruma", "osm_ref": "overture/dos", "web_status": "no_encontrada"}, force=True)
        segunda = radar.pagina_radar(r["paginacion"]["busqueda_id"], filtros={"prioridad": "media"})
        self.assertEqual([x["name"] for x in segunda["resultados"]], ["Salón Bruma"])
        self.assertEqual(segunda["total"], 2)

    def test_distingue_fuente_no_disponible_de_sin_coincidencias(self):
        overture._leer(io.StringIO(CAB + local("uno", "Peluquería Lola")))
        with patch.object(radar, "overpass", side_effect=radar.RadarError("No responde")):
            r = radar.search("", "Dentista", ("osm", "overture"), pagina=1)
        self.assertEqual(r["total"], 0)
        self.assertTrue(r["parcial"])
        self.assertEqual({x["id"]: x["estado"] for x in r["cobertura"]}, {"osm": "no_disponible", "overture": "vacia"})

    def test_remark_de_overpass_avisa_cobertura_parcial(self):
        d = {"elements": [{"type": "node", "id": 2, "lat": 41.4, "lon": 2.17,
                            "tags": {"name": "Perruqueria Lola", "shop": "hairdresser"}}], "remark": "runtime error: timeout"}
        with patch.object(radar, "fetch", return_value=json.dumps(d)):
            r = radar.search("", "Peluquería", ("osm",), pagina=1)
        self.assertEqual(r["total"], 1)
        self.assertEqual(r["cobertura"][0]["estado"], "parcial")
        self.assertIn("límite", r["cobertura"][0]["mensaje"])

    def test_osm_anuncia_caja_aproximada_de_zona_libre_pero_radio_es_exacto(self):
        item = {"type": "node", "id": 2, "lat": 41.4, "lon": 2.17,
                "tags": {"name": "Perruqueria Lola", "shop": "hairdresser"}}
        with patch.object(radar, "overpass", return_value=[item]), patch.object(
            radar, "geocode", return_value={"bbox": (41.39, 2.16, 41.41, 2.18), "area": None, "lugar": "Cruce Ficticio"}
        ):
            ciudad = radar.search("Cruce Ficticio", "Peluquería", ("osm",), pagina=1)
            radio = radar.search("", "Peluquería", ("osm",), pagina=1,
                                 centro={"lat": 41.4, "lon": 2.17, "radio": 500})
        self.assertEqual(ciudad["cobertura"][0]["estado"], "parcial")
        self.assertIn("municipios limítrofes", ciudad["cobertura"][0]["mensaje"])
        self.assertEqual(radio["cobertura"][0]["estado"], "ok")

    def test_taxonomia_evitar_falsos_por_subcadena_y_aceptar_subtipos(self):
        csv = CAB + local("barbero", "Tall de Barba", "barber")
        csv += local("pub", "Nit de Vermut", "wine_bar", "bar")
        csv += local("laboratorio", "Orto por mayor", "b2b_dental_lab", "b2b_service")
        csv += local("repair", "Cotxe Eixample", "mobile_dent_repair", "vehicle_service")
        csv += local("dent", "Salut Rialles", "orthodontics", "dental_clinic")
        csv += local("pan", "Pa de Barri", "bakery", "casual_eatery")
        csv += local("no-restaurant", "Taula Equipaments", "restaurant_equipment_and_supply", "supplier_or_distributor")
        csv += local("roba", "Clara", "womens_clothing_store", "fashion_and_apparel_store")
        overture._leer(io.StringIO(csv))
        ids = lambda actividad: [x["osm_ref"].split("/")[1] for x in overture.buscar(actividad)]
        self.assertEqual(ids("Bar / cafetería"), ["pub"])
        self.assertEqual(ids("Peluquería"), ["barbero"])
        self.assertEqual(ids("Dentista"), ["dent"])
        self.assertEqual(ids("Taller mecánico"), ["repair"])
        self.assertEqual(ids("Panadería"), ["pan"])
        self.assertEqual(ids("Restaurante"), [])
        self.assertEqual(ids("Tienda de ropa"), ["roba"])

    def test_catalan_castellano_y_etiquetas_de_osm(self):
        for texto, esperado in (("Perruqueries a Gràcia", "Peluquería"), ("Barberías", "Peluquería"),
                                 ("Busca forns de pa al Guinardó", "Panadería"), ("Les cafeteries", "Bar / cafetería"),
                                 ("Quiromassatge?", None), ("Taller mecànic", "Taller mecánico"),
                                 ("Finques a Sants", "Inmobiliaria"), ("botigues de roba", "Tienda de ropa")):
            self.assertEqual(sectores.detectar_actividad(texto), esperado)
        def nodo(id, tags):
            return {"type": "node", "id": id, "lat": 41.4, "lon": 2.17, "tags": tags}
        nodos = [nodo(1, {"name": "Ítaca", "healthcare:speciality": "sports_medicine; physiotherapy"}),
                 nodo(2, {"name": "Fisio Arquitectura", "office": "architect"}),
                 nodo(3, {"name": "Fisio Antiga", "disused:healthcare": "physiotherapist"}),
                 nodo(4, {"name": "Centre de Fisioteràpia"})]
        r = radar.parse(nodos, actividad="Fisioterapia")
        self.assertEqual([(x["osm_ref"], x["coincidencia"]) for x in r], [("node/1", "categoría"), ("node/4", "nombre")])
