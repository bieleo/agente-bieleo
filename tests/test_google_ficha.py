import json
import threading
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlsplit

from bieleo import completar, db, google_ficha, server
from tests.test_fase3 import Base


URL = ("https://www.google.es/maps/place/Perruqueria+Bieleo/"
       "@41.401,2.151,17z/data=!4m2!3m1!1s0x12:0x34!16s%2Fg%2F11zzzz?entry=ttu&g_ep=discard#ignore")


class TestGoogleFicha(Base):
    def setUp(self):
        super().setUp()
        self.bid = self._add("Carrer d'Aragó, 22")
        self.other = self._add("Carrer d'Aragó, 440")

    def _add(self, street):
        return db.add_business(dict(name="Perruqueria Bieleo", address=street, neighborhood="Eixample"), True)[1]["id"]

    def test_exact_address_and_no_local_facts_mutated(self):
        with server.ThreadingHTTPServer(("127.0.0.1", 0), server.H) as srv:
            threading.Thread(target=srv.serve_forever, daemon=True).start()

            def request(bid, body=None):
                path = f"http://127.0.0.1:{srv.server_port}/api/businesses/{bid}/google-ficha"
                raw = json.dumps(body).encode() if body is not None else None
                req = urllib.request.Request(path, raw, {"Content-Type": "application/json"})
                try:
                    with urllib.request.urlopen(req, timeout=4) as r:
                        return r.status, json.load(r)
                except urllib.error.HTTPError as e:
                    return e.status, json.load(e)

            try:
                status, result = request(self.bid)
                self.assertEqual(status, 200)
                self.assertFalse(result["confirmada"])
                u = urlsplit(result["url_busqueda"])
                self.assertEqual((u.netloc, u.path), ("www.google.com", "/maps/search/"))
                self.assertIn("Aragó, 22", parse_qs(u.query)["query"][0])
                self.assertIn("Aragó, 440", parse_qs(urlsplit(request(self.other)[1]["url_busqueda"]).query)["query"][0])
                self.assertEqual(request(self.bid, {"url": URL, "confirmar_sucursal": "true"})[0], 400)
                self.assertEqual(request(self.bid, {"url": URL, "confirmar_sucursal": True, "direccion": "otra"})[0], 400)
                status, r = request(self.bid, {"url": URL, "confirmar_sucursal": True,
                                               "direccion": result["direccion"], "nombre": result["nombre"]})
                self.assertEqual(status, 200)
                self.assertTrue(r["confirmada"])
                self.assertTrue(r["referencia"].startswith("https://www.google.com/maps/place/"))
                self.assertNotIn("entry", r["referencia"])
                self.assertIn("%2Fg%2F11zzzz", r["referencia"])
                self.assertFalse(request(self.other)[1]["confirmada"])
                self.assertEqual(completar.leer(self.bid), {})
                db.ex("UPDATE businesses SET address=? WHERE id=?", ("Otro número, 99", self.bid))
                self.assertFalse(request(self.bid)[1]["confirmada"])
                self.assertFalse(request(self.bid, {"borrar": True})[1]["confirmada"])
            finally:
                srv.shutdown()

    def test_rejects_noncanonical_hosts_and_routes(self):
        for bad in (
            "https://maps.app.goo.gl/example", "https://www.google.com@evil.example/maps/place/A/data=!4m1",
            "https://evil.example/maps/place/A/data=!4m1", "http://www.google.com/maps/place/A/data=!4m1",
            "https://www.google.com/url?q=https://evil.example/", "https://www.google.com:444/maps/place/A/data=!4m1",
            "https://www.google.com/maps/search/?api=1&query=foo", "https://www.google.com/maps/place/A/",
            "https://www.google.com/maps/place/%2e%2e/data=!4m1",
            "https://www.google.com/maps/place/A%2fb/data=!4m1",
            "https://www.google.com/maps/place/A/data=!4m1%0aevil",
            "https://www.google.com/maps/search/?api=1&query=foo&query_place_id=ChIJ1234567&redirect=https://evil.example",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                google_ficha.guardar(self.bid, {"url": bad, "confirmar_sucursal": True})
        link = "https://www.google.com/maps/search/?api=1&query=Perruqueria&query_place_id=ChIJ321313124583"
        self.assertEqual(google_ficha.guardar(self.bid, {"url": link, "confirmar_sucursal": True})["referencia"], link)

    def test_missing_address_only_browsing(self):
        bid = self._add("")
        self.assertTrue(google_ficha.estado(bid)["url_busqueda"])
        with self.assertRaisesRegex(ValueError, "dirección exacta"):
            google_ficha.guardar(bid, {"url": URL, "confirmar_sucursal": True})

    def test_owner_supplied_data_no_fake_source_and_no_maps_promotion(self):
        from bieleo import demo_privada
        source = {"tipo_fuente": "negocio", "servicios": "Corte\nManicura"}
        with self.assertRaises(ValueError):
            completar.guardar(self.bid, source)
        with self.assertRaises(ValueError):
            completar.guardar(self.bid, {"fuente": URL, "servicios": "Copiado de Maps"})
        source["confirmar_fuente_negocio"] = True
        with self.assertRaises(ValueError):
            completar.guardar(self.bid, dict(source, estado_reserva="online", reserva=URL))
        with self.assertRaises(ValueError):
            completar.guardar(self.bid, dict(source, estado_reserva="online"))
        out = completar.guardar(self.bid, dict(source, estado_reserva="online",
                                               reserva="https://booksy.com/es-es/peluqueria", fuente=URL))
        self.assertEqual(out["fuente"], "")
        self.assertEqual(out["fuente_etiqueta"], "Datos facilitados por el negocio")
        self.assertEqual(demo_privada.preparar(self.bid)["servicios"], ["Corte", "Manicura"])
        self.assertFalse(google_ficha.estado(self.bid)["confirmada"])
