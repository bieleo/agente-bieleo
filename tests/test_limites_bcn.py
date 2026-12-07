import io
from unittest.mock import patch

from bieleo import barrios, limites_bcn as limites, overture, radar
from tests.test_cobertura import CAB, local
from tests.test_fase3 import Base


class LimitesBarcelona(Base):
    def test_todo_el_desplegable_resuelve_datos_municipales_sin_red(self):
        for d, bs in barrios.DISTRITOS.items():
            distrito = limites.resolver(limites.identificador("Distrito: " + d))
            self.assertEqual(distrito.tipo, "distrito")
            for b in bs:
                self.assertEqual(limites.resolver(limites.identificador(b)).tipo, "barrio")
        self.assertEqual(limites.resolver(limites.identificador("Sant Andreu")).tipo, "barrio")
        self.assertEqual(limites.resolver(limites.identificador("Distrito: Sant Andreu")).tipo, "distrito")
        self.assertEqual(limites.resolver(limites.identificador("Gòtic")).nombre, "el Barri Gòtic")

    def test_eixample_y_guinardo_quitan_esquinas_dentro_de_la_caja_con_overture(self):
        puntos = {"Guinardó": (41.4203, 2.1736), "Can Baró": (41.418, 2.165),
                  "Sagrada Família": (41.408, 2.173), "Baix Guinardó": (41.410, 2.170),
                  "Fuera ciudad": (41.460, 2.210)}
        overture._leer(io.StringIO(CAB + "".join(local(str(i), n, lat=p[0], lon=p[1])
                                                 for i, (n, p) in enumerate(puntos.items()))))
        with patch.object(radar, "geocode", side_effect=AssertionError("nunca fuera de línea")):
            for zona, dentro, fuera in (("el Guinardó", "Guinardó", "Can Baró"),
                                       ("Distrito: Eixample", "Sagrada Família", "Baix Guinardó")):
                p = limites.resolver(limites.identificador(zona))
                self.assertTrue(limites._en_caja(p.bbox, *puntos[fuera]))
                r = radar.search(zona, "Peluquería", ("overture",), pagina=1)
                self.assertEqual([x["name"] for x in r["resultados"]], [dentro])
                self.assertEqual(r["ambito"]["precision"], "oficial")
                self.assertFalse(r["parcial"])
                self.assertEqual(radar.pagina_radar(r["paginacion"]["busqueda_id"])["ambito"], r["ambito"])
            r = radar.search("", "Peluquería", ("overture",), pagina=1)
            self.assertEqual(r["total"], 4)

    def test_osm_aplica_misma_geometria_y_no_inventa_barrio(self):
        items = [{"type": "node", "id": i, "lat": lat, "lon": lon,
                  "tags": {"name": n, "shop": "hairdresser"}} for i, (lat, lon, n) in enumerate((
                      (41.4203, 2.1736, "Local interior"), (41.418, 2.165, "Local Can Baró")))]
        with patch.object(radar, "overpass", return_value=items) as op:
            r = radar.search("el Guinardó", "Peluquería", ("osm",), pagina=1)
        self.assertEqual([x["name"] for x in r["resultados"]], ["Local interior"])
        self.assertEqual(op.call_args.args[0]["bbox"], limites.resolver(("barrio", "guinardo")).bbox)

    def test_error_no_amplia_y_no_afecta_al_radio(self):
        with patch.object(limites, "_cargar", side_effect=FileNotFoundError), \
             patch.object(radar, "overpass", return_value=[]) as op:
            r = radar.search("el Guinardó", "Peluquería", ("osm", "overture"), pagina=1)
            self.assertFalse(op.called)
            self.assertEqual(r["total"], 0)
            self.assertEqual(r["ambito"]["precision"], "no_disponible")
            self.assertIn("No se ha ampliado", r["aviso"])
            self.assertTrue(all(x["estado"] == "no_disponible" for x in r["cobertura"]))
            r = radar.search("el Guinardó", "Peluquería", ("osm",), pagina=1,
                             centro={"lat": 41.42, "lon": 2.17, "radio": 500})
            self.assertTrue(op.called)
            self.assertEqual(r["ambito"]["tipo"], "radio")

    def test_punto_sobre_frontera_oficial_compartida(self):
        import json
        features = json.loads(limites._ARCHIVO.read_text(encoding="utf-8"))["features"]
        guinardo, baro = [next(f for f in features if f["properties"]["tipo"] == "barrio" and
                               f["properties"]["codigo"] == code) for code in ("35", "34")]
        aristas = lambda f: {tuple(sorted((tuple(a), tuple(b)))) for r in f["geometry"]["coordinates"] for a, b in zip(r, r[1:])}
        compartidas = aristas(guinardo) & aristas(baro)
        self.assertTrue(compartidas)
        (x1,y1),(x2,y2) = min(compartidas)
        for zona in ("el Guinardó", "Can Baró"):
            self.assertTrue(limites.resolver(limites.identificador(zona)).contiene((y1+y2)/2, (x1+x2)/2))
