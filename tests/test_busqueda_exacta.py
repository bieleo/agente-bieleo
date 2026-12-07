import json
import threading
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlsplit

from bieleo import busqueda_exacta, db, server
from tests.test_fase3 import Base


class TestBusquedaExacta(Base):
    def setUp(self):
        super().setUp()
        self.crm = db.add_business(dict(name="Perruqueria Duoda", address="C. Buenos Aires, 12",
                                       activity="Peluquería"), True)[1]["id"]

    def row(self, ident, nombre, direccion, actividad, estado=""):
        db.ex("INSERT INTO overture_places VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (
            ident, nombre, actividad, "", direccion, "", "", 41.39, 2.15, estado, "2026-11-18", "Overture",
        ))

    def test_sin_overture_usa_crm_y_enlace_manual(self):
        r = busqueda_exacta.buscar("Perruquería Duoda", "Buenos Aires, 12", "Peluquería")
        self.assertEqual(r["estado"], "coincidencias_exactas")
        self.assertEqual(r["candidatos"][0]["id_crm"], self.crm)
        self.assertEqual(r["fuentes"][1]["estado"], "sin_importar")
        self.assertIn("Buenos Aires, 12", parse_qs(urlsplit(r["url_google"]).query)["query"][0])
        self.assertEqual(busqueda_exacta.buscar("Ejemplo no indexado")["estado"], "no_indexado")

    def test_busca_todo_con_conflictos_y_sin_autoguardar(self):
        self.row("uni", "DUODA", "Carrer d’Adolf Florensa, 8", "educational_research_institute")
        self.row("salon", "Peluquería Perruqueria Duoda", "12 Carrer De Buenos Aires", "hair_salon")
        self.row("sin", "Duoda", "", "hair_salon")
        self.row("otro", "Perruqueria Duoda", "Plaça Buenos Aires, 12", "hair_salon")
        self.row("cerrado", "Duoda histórico", "Carrer de Buenos Aires, 12", "hair_salon", "permanently_closed")
        r = busqueda_exacta.buscar("Duoda", "Carrer Buenos Aires 12", "Peluquería")
        rr = {c["ref"]: c for c in r["candidatos"]}
        self.assertEqual(rr["overture/salon"]["coincidencia"], "exacta")
        self.assertEqual(rr["overture/salon"]["item"]["actividad"], "Peluquería")
        self.assertEqual(rr["overture/uni"]["coincidencia"], "conflicto_direccion")
        self.assertEqual(rr["overture/uni"]["sector"], "otro")
        self.assertEqual(rr["overture/otro"]["coincidencia"], "conflicto_direccion")
        self.assertEqual(rr["overture/sin"]["coincidencia"], "sin_direccion")
        self.assertNotIn("item", rr["overture/cerrado"])
        self.assertEqual(busqueda_exacta.buscar("Duoda", "Carrer d’Adolf Florensa, 8", "Peluquería")["estado"], "otro_sector")
        self.assertEqual(busqueda_exacta.buscar("Duoda", "Carrer de Buenos Aires, 97")["estado"], "requiere_revision")
        self.assertEqual(busqueda_exacta.buscar("Duoda")["estado"], "falta_direccion")
        self.assertEqual(len(db.q("SELECT id FROM businesses")), 1)

    def test_mismo_nombre_otro_municipio_y_numero(self):
        self.row("uno", "Marca", "Carrer de Mallorca, 18, Barcelona", "cafe")
        self.row("dos", "Marca", "Carrer de Mallorca, 18, Badalona", "cafe")
        self.row("tres", "Marca", "Carrer de Mallorca, 180, Barcelona", "cafe")
        r = busqueda_exacta.buscar("Marca", "18 Carrer de Mallorca, Barcelona", "Bar / cafetería")
        self.assertEqual([x["coincidencia"] for x in r["candidatos"]], ["exacta", "conflicto_direccion", "conflicto_direccion"])

    def test_http_real_y_fuente_importada(self):
        fid = db.ex("INSERT INTO fuentes(nombre,tipo) VALUES('Mi lista','csv')")
        db.ex("INSERT INTO fuente_filas(fuente_id,nombre,actividad,direccion) VALUES(?,?,?,?)",
              (fid, "Floristeria La Petita", "Floristería", "Carrer de Girona, 23"))
        with server.ThreadingHTTPServer(("127.0.0.1", 0), server.H) as srv:
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            url = f"http://127.0.0.1:{srv.server_port}/api/radar/negocio-exacto"
            def request(d):
                q = urllib.request.Request(url, json.dumps(d).encode(), {"Content-Type": "application/json"})
                return urllib.request.urlopen(q, timeout=5)
            try:
                with request({"nombre": "Floristería La Petita", "direccion": "Girona, 23"}) as got:
                    o = json.load(got)
                self.assertEqual(o["candidatos"][0]["fuente"], "Mi lista")
                self.assertEqual(o["fuentes"][2]["coincidencias"], 1)
                with self.assertRaises(urllib.error.HTTPError) as err:
                    request({"nombre": "x"})
                self.assertEqual(err.exception.code, 400)
            finally:
                srv.shutdown()

    def test_fuera_de_zona_se_muestra_sin_filtrar(self):
        self.row("marca", "Duoda", "Buenos Aires, 12", "hair_salon")
        for area in ({"zona": "el Guinardó"}, {"centro": {"lat": 41.4203, "lon": 2.1736, "radio": 250}}):
            r = busqueda_exacta.buscar("Duoda", "Buenos Aires, 12", "Peluquería", **area)
            c = {x["ref"]: x for x in r["candidatos"]}
            self.assertEqual(len(c), 2)
            self.assertEqual(c["overture/marca"]["ubicacion"], "fuera")
            self.assertNotIn("ubicacion", c["crm/" + str(self.crm)])
            self.assertTrue(r["zona_consultada"])
        r = busqueda_exacta.buscar("Duoda", "Buenos Aires, 12", "Peluquería", zona="Distrito: Eixample")
        self.assertEqual(next(x for x in r["candidatos"] if x["ref"]=="overture/marca")["ubicacion"], "dentro")
