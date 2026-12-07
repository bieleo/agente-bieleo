"""Contrato 8B: sin envío de contenido personal, sin reintentos, sin enlaces inseguros."""
import json
import unittest
from unittest.mock import patch

from bieleo import ocho_b


class TestOchoB(unittest.TestCase):
    def setUp(self):
        self.catalogo = {"designs": [{"id": "8b-generated-0007"}, {"id": "8b-generated-0003"}]}
        self.brief = {"sections": [{"section": "Hero", "fields": [
            {"id": "title", "hint": "", "max": 80},
            {"id": "t1", "hint": "Headline", "max": 80},
            {"id": "t2", "hint": "Phone number", "max": 20},
        ]}], "images": [{"id": "i1"}]}
        self.id = "abCde12345"
        self.preview = {"id": self.id, "preview_url": "https://mcp.8b.com/p/" + self.id,
                        "download_url": "https://mcp.8b.com/download/" + self.id}

    def test_sin_confirmacion_no_envia(self):
        with patch("bieleo.ocho_b._call") as call:
            for d in ({"encargo": "peluquería"}, {"encargo": "peluquería", "confirmado": "sí"}):
                with self.assertRaises(ValueError):
                    ocho_b.generar(d)
            call.assert_not_called()

    def test_flujo_solo_con_contenido_ficticio(self):
        with patch("bieleo.ocho_b._call", side_effect=[self.catalogo,self.brief,self.preview]) as call:
            r = ocho_b.generar({"confirmado": True, "encargo": "Peluquería de Pepa, +34 666123456",
                                "datos_crm": {"nombre": "secret", "email": "casa@example.com"}})
        self.assertEqual(r["estado"], "lista")
        self.assertEqual([x["tipo"] for x in r["enlaces"]], ["vista_previa", "descarga"])
        self.assertEqual([c.args[0] for c in call.call_args_list], ["explore_designs", "get_design_brief", "generate_site"])
        payload = call.call_args_list[2].args[1]
        self.assertEqual(payload["design_id"], "8b-generated-0007")
        self.assertEqual(payload["texts"]["t2"], "")
        self.assertEqual(payload["images"]["i1"]["alt"], "Imagen ilustrativa")
        sent = json.dumps(payload)
        for value in ("Pepa", "666123456", "secret", "casa@example.com"):
            self.assertNotIn(value, sent)

    def test_no_reintenta_si_pierde_respuesta(self):
        with patch("bieleo.ocho_b._call", side_effect=[self.catalogo,self.brief,ocho_b.RemotoError("Sin Internet.")]) as call:
            r = ocho_b.generar({"confirmado": True, "encargo": "Peluquería"})
        self.assertEqual(r["estado"], "no_disponible")
        self.assertEqual(r["enlaces"], [])
        self.assertEqual(call.call_count, 3)
        self.assertIn("no se reintentó", r["mensaje"])

    def test_solo_urls_del_proveedor_sin_redireccion_reescrita(self):
        for url in ("javascript:alert(1)", "https://blog.example/p/"+self.id, "https://mcp.8b.com/p/"+self.id+"?redirect=x",
                    "https://mcp.8b.com@bad.example/p/"+self.id, "http://mcp.8b.com/p/"+self.id):
            with patch("bieleo.ocho_b._call", side_effect=[self.catalogo,self.brief,{"id": self.id,"preview_url": url}]):
                r = ocho_b.generar({"confirmado": True, "encargo": "Peluquería"})
            self.assertEqual((r["estado"], r["enlaces"]), ("sin_enlace", []))

    def test_stream_y_json_con_id_correcto(self):
        sse = b': ping\n\nevent: message\ndata: {"id":1, "result":{"test":true}}\n\n'
        self.assertEqual(ocho_b._parse_reply(sse,1), {"test":True})
        self.assertEqual(ocho_b._parse_reply(b'{"id":1, "result":{"test":true}}',1), {"test":True})
        with self.assertRaises(ocho_b.RemotoError):
            ocho_b._parse_reply(sse,2)

    def test_comprobar_es_solo_lectura(self):
        with patch("bieleo.ocho_b._post",return_value={"tools":[{"name":n} for n in ocho_b.TOOLS]}) as post:
            r = ocho_b.comprobar()
        self.assertEqual(r["estado"], "lista")
        post.assert_called_once_with("tools/list",{})
