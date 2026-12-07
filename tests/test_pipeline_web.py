import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bieleo import agents, asistente, booking, completar, db, llm, publicidad, sitebuilder, video


class PipelineWeb(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for obj, campo, valor in [(db, "DATA", Path(d.name)), (agents, "PACE", 0)]:
            p = patch.object(obj, campo, valor)
            p.start()
            self.addCleanup(p.stop)
        db.init()
        db.ex(sitebuilder.EXPORT_SCHEMA)

    @staticmethod
    def negocio(nombre, sector, **datos):
        return db.add_business(dict(name=nombre, activity=sector, **datos), True)[1]["id"]

    @staticmethod
    def esperar(bid):
        for _ in range(160):
            r = agents.runs(bid)
            if r["tasks"] and not any(t["status"] in ("pendiente", "trabajando") for t in r["tasks"]):
                return r
            time.sleep(.025)
        raise AssertionError("El encargo no terminó")

    def test_fuentes_por_negocio_espera_no_impide_borrador_y_no_inventa(self):
        a = self.negocio("Casa Mar", "Restaurante", address="Carrer Blau 11")
        b = self.negocio("Fisio Blanc", "Fisioterapia")
        completar.guardar(a, {"tipo_fuente": "negocio", "confirmar_fuente_negocio": True,
                             "servicios": "Menú de mediodía del local", "horarios": "Martes 12:00–15:00"})
        for bid in (a, b):
            agents.request_web(bid)
        ra, rb = self.esperar(a), self.esperar(b)
        for r in (ra, rb):
            self.assertEqual({t["status"] for t in r["tasks"]}, {"hecha"})
            self.assertFalse(r["tasks"][-1]["result"]["listo_publicacion"])
            self.assertEqual(r["tasks"][-1]["result"]["estado"], "borrador_apto")
            self.assertEqual(r["tasks"][2]["handoff"]["recibe"][1]["paso"], "imagenes")
        self.assertIn("Menú de mediodía", sitebuilder.render_served(a))
        self.assertIn("Martes 12:00–15:00", sitebuilder.render_served(a))
        self.assertIn("Datos facilitados por el negocio", json.dumps(ra, ensure_ascii=False))
        self.assertNotIn("Menú de mediodía", sitebuilder.render_served(b))
        self.assertNotIn("Martes 12:00–15:00", sitebuilder.render_served(b))
        self.assertNotIn("Corte mujer", sitebuilder.render_served(b))
        self.assertNotIn("0 €", sitebuilder.render_served(b))
        self.assertNotIn('id="reservar"', sitebuilder.render_served(b))
        self.assertIn("fisioterapia", sitebuilder.get_site(b)["content"]["hero"]["image"])
        self.assertIn("contacto", [x["campo"] for x in rb["trace"][-1]["pendientes"]])

    def test_ollama_no_termina_pero_web_local_e_independientes_avanzan(self):
        bid = self.negocio("Punto Café", "Cafetería")
        with patch.object(sitebuilder, "textos_ia", side_effect=llm.LLMError("sin conexión")),                 patch.dict(agents.STEPS, {"imagenes": lambda *_: (_ for _ in ()).throw(OSError("carpeta no disponible"))}):
            run_id = agents.request_web(bid)
            r = self.esperar(bid)
        self.assertEqual(r["run_id"], run_id)
        self.assertEqual([x["status"] for x in r["tasks"]],
                         ["hecha", "fallida", "hecha", "hecha", "hecha", "hecha"])
        t = r["tasks"][1]
        self.assertIn("carpeta", t["error"])
        self.assertIn("plantilla local", r["tasks"][2]["result"]["ia"])
        self.assertEqual(sitebuilder.get_site(bid)["content"]["hero"]["image"], "")
        self.assertNotIn("0 €", str(publicidad.datos_base(bid)))
        self.assertEqual(len(video._escenas_base(bid)), 5)

    def test_reanudar_tras_guardar_web_no_duplica_version_ni_borra_edicion(self):
        bid = self.negocio("Flores Samba", "Floristería")
        run_id = agents.request_web(bid)
        r = self.esperar(bid)
        sitebuilder.edit(bid, {"hero.headline": "Flores Samba, a tu ritmo"})
        v2 = sitebuilder.get_site(bid)["version"]
        db.ex("UPDATE tasks SET status='trabajando' WHERE business_id=? AND run_id=? AND key='web'", (bid, run_id))
        self.assertTrue(agents.runs(bid)["interrumpido"])
        agents.resume(run_id)
        nuevo = self.esperar(bid)
        self.assertEqual(sitebuilder.get_site(bid)["version"], v2)
        self.assertEqual(sitebuilder.get_site(bid)["content"]["hero"]["headline"], "Flores Samba, a tu ritmo")
        self.assertEqual(nuevo["tasks"][1]["result"], r["tasks"][1]["result"])
        self.assertIn("versión", nuevo["tasks"][2]["result"]["avisos"][0].lower())

    def test_calidad_detecta_texto_de_otro_sector_sin_agenda(self):
        bid = self.negocio("Taller Rodar", "Taller mecánico")
        agents.request_web(bid)
        self.esperar(bid)
        sitebuilder.edit(bid, {"hero.sub": "Nuestra peluquería y el lavacabezas"})
        with patch.object(booking, "slots") as slots:
            r = agents.step_calidad(bid, None)
        slots.assert_not_called()
        self.assertEqual(r["estado"], "requiere_revision")
        self.assertFalse(next(x for x in r["checks"] if x["name"] == "Sector y contenido")["ok"])
        self.assertFalse(r["listo_publicacion"])

    def test_confirmar_cero_explicito_no_hereda_ceros_de_ejemplo_y_real_no_reserva(self):
        bid = self.negocio("Peluquería Iris", "Peluquería")
        agents.request_web(bid)
        self.esperar(bid)
        self.assertNotIn("0 €", sitebuilder.render_served(bid))
        sitebuilder.edit(bid, {"services.0.name": "Asesoramiento", "services.0.price": 0, "services.0.minutes": 30})
        c = sitebuilder.get_site(bid)["content"]
        self.assertTrue(c["services"][0]["precio_confirmado"] and c["services"][0]["duracion_confirmada"])
        real, derivado = asistente._pensar(bid, asistente.get_config(bid), {}, "quiero reservar", 0, real=True)
        self.assertTrue(derivado)
        self.assertIn("No puedo confirmar una reserva", real[0])


if __name__ == "__main__":
    unittest.main()
