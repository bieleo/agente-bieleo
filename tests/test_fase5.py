import json, tempfile, threading, unittest, urllib.error, urllib.parse, urllib.request
from pathlib import Path
from bieleo import agents, db, diba, foursquare, radar, secretos, server
from tests.test_fase3 import Base

CSV = ("ENS;NOM_COMERCIAL;DESCRIPCIO_ACTIVITAT;CLASSIFICACIO;TIPUS_VIA;NOM_VIA;NUMERO;CODI_POSTAL;BARRI;UTM_X;UTM_Y;ESTAT\n"
       "Ajuntament de Badalona;Pelu Rosa;PERRUQUERIA;Activitat de serveis;CARRER;Sant Joan;12;08911;Centre;;;Actiu\n"
       "Ajuntament de Cardedeu;PLANXISTERIA RODRI;TALLER MECANIC;Activitat de serveis;CARRER;Major;3;08440;;;;Actiu\n"
       "Ajuntament de Badalona;;PERRUQUERIA I ESTETICA;Activitat de serveis;AVINGUDA;Marti Pujol;5;08912;Llefià;430500;4582500;Actiu\n"
       "Ajuntament d'Esplugues de Llobregat;Bar Pau;BAR CAFETERIA;Activitat de serveis;CARRER;Gran;1;08950;;;;Actiu\n")
DIBA = "2024_cens_gia.csv"


class TestDiputacio(Base):
    def importar(self):
        (diba.carpeta() / DIBA).write_text(CSV, encoding="utf-8")
        info = diba.cabeceras(DIBA)
        return diba.importar(DIBA, info["detectado"]), info

    def test_importar_y_buscar_por_municipio(self):
        n, info = self.importar()
        d = info["detectado"]
        self.assertEqual((n, d["municipio"], d["nombre"], d["actividad"], d["nom_via"], d["tipus_via"], d["numero"], d["cp"], d["barrio"], d["x"], d["y"], d["estado"]),
                         (4, "ENS", "NOM_COMERCIAL", "DESCRIPCIO_ACTIVITAT", "NOM_VIA", "TIPUS_VIA", "NUMERO", "CODI_POSTAL", "BARRI", "UTM_X", "UTM_Y", "ESTAT"))
        self.assertEqual(diba.municipios(), ["Badalona", "Cardedeu", "Esplugues de Llobregat"])      # «Ajuntament de/d'» fuera
        r = diba.buscar("", "Peluquería", "Badalona")
        self.assertEqual(sorted(x["name"] for x in r), ["Pelu Rosa", "Sin nombre · PERRUQUERIA I ESTETICA"])
        rosa = [x for x in r if x["name"] == "Pelu Rosa"][0]
        self.assertEqual((rosa["address"], rosa["fuente"], rosa["sources"]["name"]["url"]), ("CARRER Sant Joan 12, 08911", "Diputació BCN", diba.URL_DATOS))
        self.assertIn("puede haber cambiado", rosa["aviso_dato"])
        sin = [x for x in r if x["sin_nombre"]][0]
        self.assertTrue(41.3 < sin["lat"] < 41.5 and 2.0 < sin["lon"] < 2.3)                             # coordenadas desde UTM
        self.assertEqual([x["name"] for x in diba.buscar("Centre", "Peluquería", "Badalona")], ["Pelu Rosa"])
        self.assertEqual(diba.buscar("", "Peluquería", "Barcelona"), [])                                  # Barcelona ciudad no está en este fichero de prueba
        self.assertEqual(diba.buscar("Distrito: Gràcia", "Peluquería", "Badalona"), [])
        self.assertEqual([x["name"] for x in diba.buscar("", "Bar / cafetería", "Esplugues de Llobregat")], ["Bar Pau"])
        with self.assertRaises(ValueError):
            diba.importar(DIBA, {"nombre": "NOM_COMERCIAL"})
        with self.assertRaises(ValueError):
            diba.cabeceras("../bieleo.db")

    def test_integrada_en_el_radar_con_municipio(self):
        self.importar()
        consultas = []
        nom = json.dumps([{"lat": "41.54", "lon": "2.11", "boundingbox": ["41.50", "41.57", "2.05", "2.18"], "osm_type": "relation", "osm_id": 42}])
        ovp = json.dumps({"elements": [{"type": "node", "id": 7, "lat": 41.45, "lon": 2.24, "tags": {"name": "Pelu OSM"}}]})
        def fake(url, data=None, timeout=30):
            consultas.append(urllib.parse.unquote(url))
            return nom if "nominatim" in url else ovp
        radar.http = fake
        r = radar.search("", "Peluquería", ("osm", "censo", "diba"), "Badalona")
        self.assertIn("Badalona, Barcelona, España", consultas[0].replace("+", " "))
        self.assertEqual(sorted(x["name"] for x in r["resultados"]), ["Pelu OSM", "Pelu Rosa", "Sin nombre · PERRUQUERIA I ESTETICA"])
        self.assertEqual(r["municipio"], "Badalona")
        self.assertTrue(any("solo cubre la ciudad de Barcelona" in a for a in r["avisos"]))              # el censo del Ajuntament no aplica fuera de Barcelona
        self.assertEqual(set(r["fuentes"]), {"OpenStreetMap", "Diputació BCN"})
        radar.search("Centre", "Peluquería", ("osm",), "Badalona")
        self.assertTrue(any("Centre, Badalona, España" in c.replace("+", " ") for c in consultas))                       # barrio dentro del municipio
        db.ex("DELETE FROM http_cache")
        radar.http = lambda url, data=None, timeout=30: json.dumps([{"lat": "48.8", "lon": "2.3", "boundingbox": ["48", "49", "2", "3"]}])
        with self.assertRaises(radar.RadarError):
            radar.search("", "Peluquería", ("osm",), "Badalona")                                          # fuera de la provincia: se rechaza

    def test_sin_importar_avisa(self):
        radar.http = lambda url, data=None, timeout=30: "[]"
        r = radar.search("", "Peluquería", ("diba",), "Barcelona")
        self.assertEqual(r["resultados"], [])
        self.assertTrue(any("aún no está importado" in a for a in r["avisos"]))


def fsq_resp(*lugares, siguiente=None):
    return 200, {"results": list(lugares)}, ({"Link": '<%s>; rel="next"' % siguiente} if siguiente else {})


def lugar(i, nombre, lat=41.4001, lon=2.1601, **extra):
    return dict({"fsq_place_id": "f%d" % i, "name": nombre, "latitude": lat, "longitude": lon, "location": {"address": "Carrer Verdi 5", "postcode": "08012", "locality": "Barcelona"},
                 "tel": "+34 931 000 00%d" % i, "website": "https://f%d.example" % i}, **extra)


class TestFoursquare(Base):
    GEO = {"bbox": (41.39, 2.15, 41.41, 2.17), "area": None}

    def setUp(self):
        super().setUp()
        self.visto = []
        foursquare.guardar_config({"clave": "FSQ_KEY", "tope": 5})
        pag = {"n": 0}
        def fake(url, headers, timeout=20):
            self.visto.append((url, headers))
            pag["n"] += 1
            if pag["n"] % 2 == 1:
                return fsq_resp(lugar(1, "Pelu Marta"), lugar(2, "Cerrada", date_closed="2023-01-01"), lugar(3, "Lejos", lat=41.9, lon=3.0),
                                siguiente="https://places-api.foursquare.com/places/search?cursor=abc")
            return fsq_resp(lugar(4, "Barber Nuevo", lat=41.402, lon=2.162))
        foursquare.http = fake

    def test_busqueda_cabeceras_paginas_y_mapeo(self):
        r = foursquare.buscar(self.GEO, "Peluquería")
        self.assertEqual([x["name"] for x in r], ["Pelu Marta", "Barber Nuevo"])                         # cerrada y fuera de zona descartadas
        url, h = self.visto[0]
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        self.assertEqual((h["Authorization"], h["X-Places-Api-Version"], q["query"][0], q["limit"][0]), ("Bearer FSQ_KEY", foursquare.VERSION, "peluquería", "50"))
        self.assertTrue(q["ll"][0].startswith("41.4000") and int(q["radius"][0]) >= 400)
        self.assertIn("cursor=abc", self.visto[1][0])
        a = r[0]
        self.assertEqual((a["osm_ref"], a["phone"], a["web_status"], a["fuente"], a["solo_vivo"], a["restringida"]), ("fsq/f1", "+34 931 000 001", "encontrada", "Foursquare", True, True))
        self.assertEqual(foursquare.estado()["usadas"], 2)

    def test_no_guarda_nada_ni_cachea(self):
        radar.http = lambda url, data=None, timeout=30: json.dumps([{"lat": "41.40", "lon": "2.16", "boundingbox": ["41.39", "41.41", "2.15", "2.17"], "osm_type": "relation", "osm_id": 1}]) if "nominatim" in url else json.dumps({"elements": []})
        radar.search("la Vila de Gràcia", "Peluquería", ("fsq",))
        self.assertEqual(db.q("SELECT COUNT(*) n FROM http_cache WHERE k LIKE '%foursquare%'")[0]["n"], 0)
        self.assertEqual(db.q("SELECT COUNT(*) n FROM businesses")[0]["n"], 0)
        self.assertNotIn("Pelu Marta", json.dumps(db.q("SELECT * FROM activity_log")))
        self.assertNotIn("Pelu Marta", json.dumps(db.q("SELECT * FROM chat_msgs")))

    def test_tope_mensual(self):
        foursquare.guardar_config({"tope": 3})
        foursquare.buscar(self.GEO, "Peluquería")            # 2 llamadas
        with self.assertRaises(radar.RadarError):
            foursquare.buscar(self.GEO, "Peluquería")        # la 3.ª entra y la 4.ª se corta
            foursquare.buscar(self.GEO, "Peluquería")
        self.assertLessEqual(foursquare.estado()["usadas"], 3)
        r = radar.search("", "Peluquería", ("fsq",))
        self.assertTrue(any("tope mensual" in a for a in r["avisos"]))

    def test_errores_explicados(self):
        for codigo, texto in ((401, "rechaza la clave"), (429, "más despacio"), (500, "error 500")):
            foursquare.http = lambda url, headers, timeout=20, c=codigo: (c, {}, {})
            with self.assertRaises(radar.RadarError) as e:
                foursquare.buscar(self.GEO, "Peluquería")
            self.assertIn(texto, str(e.exception))
        def caida(url, headers, timeout=20): raise OSError("x")
        foursquare.http = caida
        with self.assertRaises(radar.RadarError):
            foursquare.buscar(self.GEO, "Peluquería")
        secretos.borrar("foursquare")
        with self.assertRaises(radar.RadarError) as e:
            foursquare.buscar(self.GEO, "Peluquería")
        self.assertIn("Falta la clave", str(e.exception))
        foursquare.guardar_config({"clave": "K2"})
        self.assertEqual(secretos.leer("foursquare"), "K2")
        self.assertNotIn("K2", json.dumps(foursquare.estado()))                                          # la clave nunca sale al estado

    def test_duplicados_con_otras_fuentes_no_copian_datos(self):
        nom = json.dumps([{"lat": "41.40", "lon": "2.16", "boundingbox": ["41.39", "41.41", "2.15", "2.17"], "osm_type": "relation", "osm_id": 1}])
        ovp = json.dumps({"elements": [{"type": "node", "id": 1, "lat": 41.4001, "lon": 2.1601, "tags": {"name": "Pelu Marta"}}]})
        radar.http = lambda url, data=None, timeout=30: nom if "nominatim" in url else ovp
        r = radar.search("la Vila de Gràcia", "Peluquería", ("osm", "fsq"))
        nombres = sorted(x["name"] for x in r["resultados"])
        self.assertEqual(nombres, ["Barber Nuevo", "Pelu Marta"])                                        # Pelu Marta una sola vez
        marta = [x for x in r["resultados"] if x["name"] == "Pelu Marta"][0]
        self.assertEqual((marta["phone"], marta["fuente"], marta["tambien_en"]), ("", "OpenStreetMap", ["Foursquare"]))   # sin copiar su teléfono
        self.assertEqual(r["fuentes"], ["OpenStreetMap", "Foursquare"])

    def test_anadir_al_crm_respeta_las_condiciones(self):
        srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        item = foursquare.buscar(self.GEO, "Peluquería")[0]
        def post(b):
            rq = urllib.request.Request(base + "/api/radar/add", method="POST", data=json.dumps(b).encode(), headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(rq) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        code, res = post({"item": item, "actividad": "Peluquería"})
        self.assertEqual((code, res.get("requiere_manual")), (400, True))                                # sin datos escritos por ti: no se guarda nada
        code, res = post({"item": item, "actividad": "Peluquería", "manual": {"name": "Peluquería Marta", "phone": "931111111"}})
        self.assertEqual(code, 200)
        b = db.get_full(res["id"])
        self.assertEqual((b["name"], b["phone"], b["osm_ref"], b["address"], b["web_url"]), ("Peluquería Marta", "931111111", "fsq/f1", "", ""))   # solo el id + lo que escribiste
        self.assertIn("escritos por ti", b["source"])
        foursquare.guardar_config({"guardar": True})                                                      # acuerdo Enterprise: se guarda todo
        item2 = foursquare.buscar(self.GEO, "Peluquería")[1]
        self.assertFalse(item2["restringida"])
        code, res = post({"item": item2, "actividad": "Peluquería"})
        b2 = db.get_full(res["id"])
        self.assertEqual((b2["name"], b2["address"]), ("Barber Nuevo", "Carrer Verdi 5, 08012"))
        again = radar.mark_saved([dict(item, guardado=None)])
        self.assertEqual(again[0]["guardado"], b["id"])                                                   # y se reconoce como guardado por su id
        srv.shutdown()

    def test_probar_clave(self):
        foursquare.http = lambda url, headers, timeout=20: fsq_resp(lugar(1, "X"))
        self.assertIn("funciona", foursquare.probar())
        self.assertEqual(foursquare.estado()["usadas"], 1)


if __name__ == "__main__":
    unittest.main()
