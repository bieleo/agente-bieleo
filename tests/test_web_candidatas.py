import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from bieleo import db, web_candidatas as web


class TestCandidatas(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        data = patch.object(db, "DATA", Path(temporal.name))
        data.start()
        self.addCleanup(data.stop)
        db.init()

    def config(self):
        web.configurar({"puerto": 8878})

    def test_sin_configuracion_no_sale_a_la_red_y_no_marca_ausencia(self):
        with patch.object(web, "_searxng") as net:
            r = web.buscar("Ángel of Light", "Carrer de la Indústria, 215")
        net.assert_not_called()
        self.assertEqual(r["estado"], "pendiente")
        self.assertEqual(r["candidatas"], [])
        self.assertIn("no se puede concluir", r["aviso"])
        q = parse_qs(urlsplit(r["buscar_manual"]).query)["q"][0]
        self.assertIn("Indústria, 215", q)

    def test_overture_importado_reconoce_sucursales_sin_guardar_cambios(self):
        def place(i, street, url):
            db.ex("INSERT INTO overture_places(id,nombre,direccion,web,estado) VALUES(?,?,?,?,?)",
                  (i, "Llongueras", street, url, "operating"))
        place("A", "Carrer de Balmes 135", "https://llongueras.com/barcelona")
        place("B", "Carrer d'Aragó 278", "https://llongueras.com/barcelona")
        db.ex("INSERT INTO businesses(name,address) VALUES(?, ?)", ("Llongueras", "C/ Balmes 135"))
        with patch.object(web, "_searxng") as net:
            r = web.buscar("Llongueras", "C/ Balmes 135")
        net.assert_not_called()
        self.assertEqual(r["estado"], "candidatas")
        self.assertEqual([x["coincidencia"] for x in r["candidatas"]], ["direccion_exacta", "conflicto_direccion"])
        self.assertEqual({x["fuente"] for x in r["candidatas"]}, {"Overture importado"})
        actual = db.q("SELECT web_status, web_url FROM businesses")[0]
        self.assertEqual(actual, {"web_status": "sin_comprobar", "web_url": ""})

    def test_angel_proveedor_no_equivale_a_web_y_219_no_coincide_con_215(self):
        self.config()
        resultados = [
            {"url": "https://booksy.com/es-es/angel-of-light", "title": "<b>Ángel of Light</b>",
             "content": "Carrer de la Indústria, 219, 08025 Barcelona · Reservar"},
            {"url": "https://angeloflight.com/?utm_source=buscador", "title": "Ángel of Light | Inicio",
             "content": "Visítanos en C/ Indústria, 215, Barcelona"},
            {"url": "https://instagram.com/angel_of_light", "title": "Ángel of Light | Instagram", "content": "Barcelona"},
            {"url": "https://paginasamarillas.es/angel-of-light", "title": "Ángel of Light · ficha comercial", "content": "Barcelona"},
            {"url": "https://otra.com/estudio", "title": "Otro estudio", "content": "C/ Indústria, 215"},
            {"url": "http://reservas.local/angel-of-light", "title": "Ángel of Light", "content": "C/ Indústria, 215"},
            {"url": "https://google.es/url?q=https%3A%2F%2Fangeloflight.com", "title": "Ángel of Light", "content": "C/ Indústria, 215"},
        ]
        with patch.object(web, "_searxng", return_value=(resultados, False)) as net:
            r = web.buscar("Ángel of Light", "Carrer de la Indústria 215")
        net.assert_called_once_with(8878, '"Ángel of Light" Carrer de la Indústria 215 Barcelona')
        tipos = {c["tipo"]: c for c in r["candidatas"]}
        self.assertEqual(set(tipos), {"web", "reservas", "social", "directorio"})
        self.assertEqual(tipos["web"]["url"], "https://angeloflight.com/")
        self.assertEqual(tipos["web"]["coincidencia"], "direccion_exacta")
        self.assertEqual(tipos["reservas"]["coincidencia"], "conflicto_direccion")
        self.assertIn("219", tipos["reservas"]["motivo"])
        self.assertIn("no prueba", tipos["reservas"]["motivo"])
        self.assertEqual(tipos["social"]["coincidencia"], "sin_direccion")

    def test_direccion_multiple_rango_y_numeros_que_no_son_portal(self):
        a = "Carrer de la Indústria 215B"
        self.assertEqual(web._direccion_resultado(a, "Indústria, 215B, Barcelona")[0], "direccion_exacta")
        for t in ("Calles y números: Indústria 215", "C/ Indústria 219, 08025", "C/ Indústria 215 Barcelona"):
            self.assertEqual(web._direccion_resultado(a, t)[0], "conflicto_direccion")
        for t in ("Carrer de la Marina 215B, 08025", "Teléfono 215, Indústria 08025 Barcelona",
                  "Industria 215B y Carrer de la Industria 219", "Carrer de la Industria 215-219"):
            self.assertEqual(web._direccion_resultado(a, t)[0], "sin_direccion")

    def test_mismo_nombre_de_via_con_tipo_distinto_no_es_la_misma_direccion(self):
        dir_real = "Plaça Catalunya, 14"
        self.assertEqual(web._direccion_resultado(dir_real, "En Rambla Catalunya 14")[0], "conflicto_direccion")
        self.assertEqual(web._direccion_resultado(dir_real, "", "Rambla Catalunya 14")[0], "conflicto_direccion")
        self.assertEqual(web._direccion_resultado(dir_real, "En Plaça de Catalunya 14")[0], "direccion_exacta")
        self.assertEqual(web._tipo("https://www.hazunareserva.com/duoda"), "reservas")

    def test_errores_api_y_resultados_vacios_son_distintos(self):
        self.config()
        with patch.object(web, "_searxng", side_effect=web._NoDisponible("SearXNG no respondió")):
            r = web.buscar("Duoda", "")
        self.assertEqual(r["estado"], "pendiente")
        self.assertIn("SearXNG no respondió", r["aviso"])
        with patch.object(web, "_searxng", return_value=([], True)):
            self.assertEqual(web.buscar("Duoda", "")["estado"], "pendiente")
        with patch.object(web, "_searxng", return_value=([], False)):
            self.assertEqual(web.buscar("Duoda", "")["estado"], "sin_resultados")

    def test_conexion_loopback_json_con_limites_sin_seguir_redireccion(self):
        self.config()
        with patch.object(web.http.client, "HTTPConnection") as cls:
            conn = cls.return_value
            res = conn.getresponse.return_value
            res.status = 302
            res.getheader.return_value = "https://example.com/externo"
            r = web.buscar("Duoda", "Carrer de València 81")
            cls.assert_called_once_with("127.0.0.1", 8878, timeout=web.TIMEOUT)
            self.assertEqual(conn.request.call_count, 1)
            metodo, path = conn.request.call_args.args
            self.assertEqual(metodo, "GET")
            self.assertEqual(urlsplit(path).path, "/search")
            p = parse_qs(urlsplit(path).query)
            self.assertEqual(p["format"], ["json"])
            self.assertIn("València 81", p["q"][0])
            self.assertEqual(r["estado"], "pendiente")
            res.read.assert_not_called()
            res.status = 200
            res.getheader.return_value = "application/json; charset=utf-8"
            res.read.return_value = json.dumps({"results": []}).encode()
            self.assertEqual(web.buscar("Duoda", "")["estado"], "sin_resultados")
            res.read.assert_called_once_with(web.MAX_RESPUESTA + 1)

    def test_configuracion_no_admite_hosts_puertos_invalidos_ni_redirecciones(self):
        for d in ({"puerto": True}, {"puerto": 80}, {"puerto": "8878"}, {"puerto": 70000},
                  {"puerto": 8878, "url": "https://example.com"}, {"url": "https://example.com"}, {}):
            with self.subTest(d=d), self.assertRaises(ValueError):
                web.configurar(d)
        self.assertTrue(web.configurar({"puerto": 8878})["configurado"])
        self.assertFalse(web.configurar({"puerto": None})["configurado"])


if __name__ == "__main__":
    unittest.main()
