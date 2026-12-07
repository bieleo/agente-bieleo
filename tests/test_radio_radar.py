import io
import json
import urllib.parse
from unittest.mock import patch

from bieleo import overture, radar, server
from tests.test_fase3 import Base


CENTRO = {"lat": 41.4, "lon": 2.17, "radio": 500}
CAB = "id_overture,nombre,categoria,categoria_detallada,direccion,municipio,latitud,longitud,edicion_overture,estado_actividad,web\n"


def local(id, nombre, lat, lon):
    return f"{id},{nombre},personal_or_beauty_service,hair_salon,,Barcelona,{lat},{lon},2026-11-18.0,open,\n"


class RadarRadio(Base):
    def carga(self):
        csv = (CAB + local("f", "A Fuera pero dentro de la caja", 41.404, 2.175) +
               local("l", "B Lejos", 41.403, 2.17) +
               local("n", "Z Cerca", 41.4005, 2.17))
        overture._leer(io.StringIO(csv))

    def test_overture_radio_exacto_sin_red_orden_y_tope(self):
        self.carga()
        with patch.object(radar, "geocode", side_effect=AssertionError("No debería consultar Nominatim")):
            r = radar.search("la Vila de Gràcia", "Peluquería", ("overture",), centro=CENTRO)
        self.assertEqual(r["centro"], CENTRO)
        self.assertEqual(r["fuentes"], ["Overture Places"])
        self.assertEqual([x["osm_ref"] for x in r["resultados"]], ["overture/n", "overture/l"])
        self.assertEqual([x["distancia_m"] for x in r["resultados"]], [56, 334])
        nearest = overture.buscar("Peluquería", radar._caja_circulo(CENTRO), 1, CENTRO)
        self.assertEqual([x["osm_ref"] for x in nearest], ["overture/n"])

    def test_osm_usa_around_y_revalida_centros(self):
        def poi(id, lat, lon):
            return {"type": "way", "id": id, "center": {"lat": lat, "lon": lon},
                    "tags": {"name": f"Pelu {id}", "shop": "hairdresser"}}

        response = {"elements": [poi(1, 41.403, 2.17), poi(2, 41.404, 2.175), poi(3, 41.4005, 2.17)]}
        with patch.object(radar, "fetch", return_value=json.dumps(response)) as http, \
             patch.object(radar, "geocode", side_effect=AssertionError("No debería consultar Nominatim")):
            r = radar.search("", "Peluquería", ("osm",), centro=CENTRO)
        q = urllib.parse.unquote(http.call_args.args[1])
        self.assertIn("(around:500.0,41.4000000,2.1700000)", q)
        self.assertEqual([x["osm_ref"] for x in r["resultados"]], ["way/3", "way/1"])

    def test_importada_sigue_si_osm_falla(self):
        self.carga()
        with patch.object(radar, "overpass", side_effect=radar.RadarError("No responde")):
            r = radar.search("", "Peluquería", ("osm", "overture"), centro=CENTRO)
        self.assertEqual(len(r["resultados"]), 2)
        self.assertTrue(any("OpenStreetMap" in a for a in r["avisos"]))

    def test_validacion_y_fuentes_vacias(self):
        for c in ({}, {"lat": True, "lon": 2, "radio": 500}, {"lat": 41, "lon": 2, "radio": 5001},
                  {"lat": "NaN", "lon": 2, "radio": 500}, {"lat": 41, "lon": 180.1, "radio": 500}):
            with self.assertRaises(ValueError):
                radar.search("", "Peluquería", ("overture",), centro=c)
        self.assertEqual(server.r_radar((), {}, {"actividad": "Peluquería", "fuentes": []})[0], 400)

    def test_busqueda_normal_no_incluye_distancias(self):
        self.carga()
        r = radar.search("", "Peluquería", ("overture",))
        self.assertEqual(len(r["resultados"]), 3)
        self.assertIsNone(r["centro"])
        self.assertTrue(all("distancia_m" not in x for x in r["resultados"]))
