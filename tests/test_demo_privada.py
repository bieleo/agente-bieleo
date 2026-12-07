"""El borrador no publica, no fabrica datos y no toca las webs existentes."""
from bieleo import completar, db, demo_privada
from tests.test_fase3 import Base


class TestDemoPrivada(Base):
    def setUp(self):
        super().setUp()
        db.ex(demo_privada.SCHEMA)
        self.bid = db.add_business({"name": "Perruqueria <Bieleo>", "activity": "Peluquería"}, True)[1]["id"]

    def ficha(self, status, link=""):
        return completar.guardar(self.bid, {
            "fuente": "https://negocio.example/",
            "estado_reserva": status,
            "reserva": link,
            "servicios": "Corte\nManicura",
        })

    def test_sin_ficha_no_inventa(self):
        self.assertEqual(demo_privada.leer(self.bid), {})
        self.assertEqual(demo_privada.render(self.bid), "")
        with self.assertRaises(LookupError):
            demo_privada.guardar(self.bid, {"titulo": "Nuevo"})
        d = demo_privada.preparar(self.bid)
        self.assertEqual(d["servicios"], [])
        self.assertEqual(d["enlace_reserva"], "")
        html = demo_privada.render(self.bid)
        self.assertIn("Perruqueria &lt;Bieleo&gt;", html)
        self.assertIn("Demo privada", html)
        self.assertNotIn("<a href=", html)
        self.assertNotIn("<form", html)
        self.assertNotIn("<script", html)
        self.assertFalse(db.q("SELECT * FROM sites"))
        self.assertFalse(db.q("SELECT * FROM bookings"))

    def test_usa_agenda_existente_y_preserva_ediciones(self):
        link = "https://booksy.com/es-es/mi-ficha?origen=web&dispositivo=movil"
        self.ficha("enlace_visible", link)
        d = demo_privada.preparar(self.bid)
        self.assertEqual(d["servicios"], ["Corte", "Manicura"])
        self.assertEqual(d["enlace_reserva"], link)
        out = demo_privada.guardar(self.bid, {"titulo": "<script>alert(1)</script>", "servicios": ["Corte", "<script>"]})
        self.assertEqual(out, demo_privada.preparar(self.bid))
        html = demo_privada.render(self.bid)
        self.assertNotIn("<script>", html)
        self.assertIn("origen=web&amp;dispositivo=movil", html)
        self.assertIn("<li>&lt;script&gt;</li>", html)
        self.assertEqual(completar.leer(self.bid)["servicios"], ["Corte", "Manicura"])

    def test_solo_enlaces_de_reservas_revisados(self):
        link = "https://booksy.com/es-es/mi-ficha"
        self.ficha("solo_telefono", link)
        self.assertEqual(demo_privada.preparar(self.bid)["enlace_reserva"], "")
        with self.assertRaises(ValueError):
            demo_privada.guardar(self.bid, {"enlace_reserva": "javascript:alert(1)"})
        with self.assertRaises(ValueError):
            demo_privada.guardar(self.bid, {"enlace_reserva": link})
        self.ficha("online", link)
        demo_privada.guardar(self.bid, {"enlace_reserva": link})
        self.assertIn(link, demo_privada.render(self.bid))
        self.ficha("sin_revisar")
        self.assertNotIn(link, demo_privada.render(self.bid))
