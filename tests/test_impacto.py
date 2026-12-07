import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from bieleo import asistente, completar, db, impacto, llm, publicidad, server, sitebuilder, video


class ActualizarAfectados(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(db, "DATA", Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)
        db.init()
        self.bid = db.add_business(dict(name="Taller Prova", activity="Taller mecánico"), True)[1]["id"]
        self.ficha()
        with patch.object(llm, "disponible", return_value=False):
            sitebuilder.build(self.bid)
        self.cartel = publicidad.crear(self.bid)
        self.video = video.crear(self.bid)

    def ficha(self, horario="Lunes 09:00–13:00", servicio="Cambio de aceite", link="https://taller.example/cita"):
        return completar.guardar(self.bid, dict(tipo_fuente="negocio", confirmar_fuente_negocio=True, servicios=servicio,
                                               horarios=horario, estado_reserva="online" if link else "sin_revisar", reserva=link))

    def aprobar(self, grupos, guardar_manual=True, v=None):
        v = v or impacto.vista(self.bid)
        return impacto.aplicar(self.bid, dict(grupos=grupos, firma=v["firma"], confirmar=True, conservar_manual=guardar_manual))

    def test_selectivo_y_preserva_ediciones(self):
        sitebuilder.edit(self.bid, {"hero.headline": "Portada propia", "brand.primary": "#123456"})
        publicidad.actualizar(self.cartel, {"titular": "Mi campaña", "subtitulo": "Campaña de mi negocio"})
        escenas = video.get(self.video)["data"]["escenas"]
        escenas[3]["duracion"] = 6.5
        video.actualizar(self.video, {"escenas": escenas})
        s, c = sitebuilder.get_site(self.bid), publicidad.get(self.cartel)
        self.ficha(horario="Martes 11:00–17:00", servicio="Revisión de frenos", link="")
        self.assertEqual(sitebuilder.get_site(self.bid), s)
        self.assertEqual(publicidad.get(self.cartel), c)
        self.assertEqual({g["id"] for g in impacto.vista(self.bid)["grupos"]}, {"web","cartel","video","asistente"})
        with patch.object(llm, "chat", side_effect=AssertionError("no llama IA")):
            self.assertEqual(self.aprobar(["web"])["web"], 1)
            pendiente, _ = asistente._pensar(self.bid, asistente.get_config(self.bid), {}, "¿Qué horario tenéis?", "p")
            self.assertIn("Lunes", pendiente[0])
            self.assertEqual(self.aprobar(["cartel","video","asistente"]), {"web":0,"creativos":2,"asistente":1})
        out = sitebuilder.get_site(self.bid)
        self.assertEqual(out["version"], s["version"] + 1)
        self.assertEqual(out["content"]["hero"]["headline"], "Portada propia")
        self.assertEqual(out["content"]["brand"]["primary"], "#123456")
        self.assertIn("Martes", sitebuilder.render_served(self.bid))
        self.assertEqual(publicidad.get(self.cartel)["data"]["titular"], "Mi campaña")
        self.assertEqual(publicidad.get(self.cartel)["data"]["subtitulo"], "Campaña de mi negocio")
        self.assertEqual(publicidad.get(self.cartel)["data"]["puntos"], ["Revisión de frenos"])
        v = video.get(self.video)["data"]["escenas"][3]
        self.assertEqual((v["duracion"], v["texto"]), (6.5, "Martes 11:00–17:00"))
        self.assertEqual(len(db.q("SELECT id FROM impacto_historial WHERE business_id=?", (self.bid,))), 2)
        r, _ = asistente._pensar(self.bid, asistente.get_config(self.bid), {}, "¿Qué horario tenéis?", "p")
        self.assertIn("Martes", r[0])
        self.assertEqual(impacto.vista(self.bid)["grupos"], [])

    def test_propuesta_caducada_y_servicios_manuales(self):
        self.ficha(servicio="Alineado")
        v = impacto.vista(self.bid)
        sitebuilder.edit(self.bid, {"services.0.name": "Ajuste personalizado", "services.0.price": 30})
        with self.assertRaisesRegex(ValueError, "Cambió"):
            self.aprobar(["web"], v=v)
        with self.assertRaisesRegex(ValueError, "manuales"):
            self.aprobar(["web"], guardar_manual=False)
        self.aprobar(["web"])
        self.assertEqual(sitebuilder.get_site(self.bid)["content"]["services"][0]["name"], "Ajuste personalizado")
        self.assertEqual(sitebuilder.get_site(self.bid)["content"]["services"][0]["price"], 30)

    def test_proteccion_del_canal_real(self):
        asistente.save_config(self.bid, {"canal":"whatsapp", "faqs":[{"q":"Garantía", "a":"Consultar en taller"}]})
        db.ex("UPDATE assistants SET active=1 WHERE business_id=?", (self.bid,))
        config = db.q("SELECT * FROM assistants")[0]
        self.ficha(horario="Miércoles 12:00–18:00", link="https://nuevo.example/cita")
        self.aprobar(["web","asistente"])
        cfg = asistente.get_config(self.bid)
        def respuesta(t, real):
            return " ".join(asistente._pensar(self.bid, cfg, {}, t, "p", real=real)[0])
        self.assertIn("Lunes", respuesta("horario", True))
        self.assertIn("Miércoles", respuesta("horario", False))
        self.assertNotIn("nuevo.example", respuesta("quiero reservar", True))
        self.assertIn("nuevo.example", respuesta("quiero reservar", False))
        self.assertEqual(db.q("SELECT * FROM assistants")[0], config)
        self.assertEqual(db.q("SELECT * FROM bookings"), [])

    def test_endpoint_preview_y_no_cruza_negocios(self):
        otro = db.add_business({"name":"Otro", "activity":"Taller mecánico"}, True)[1]["id"]
        self.ficha(horario="Domingos")
        with server.ThreadingHTTPServer(("127.0.0.1",0),server.H) as s:
            threading.Thread(target=s.serve_forever,daemon=True).start()
            url = f"http://127.0.0.1:{s.server_port}/api/businesses/"
            try:
                with urllib.request.urlopen(url+str(self.bid)+"/afectados") as z:
                    p = json.load(z)
                self.assertEqual(len(p["grupos"]), 4)
                with urllib.request.urlopen(url+str(otro)+"/afectados") as z:
                    self.assertEqual(json.load(z)["grupos"], [])
            finally:
                s.shutdown()
