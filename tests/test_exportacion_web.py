import io
import zipfile
from unittest.mock import patch

from bieleo import completar, db, sitebuilder
from tests.test_fase3 import Base


class TestExportacionWeb(Base):
    def setUp(self):
        super().setUp()
        db.ex(sitebuilder.EXPORT_SCHEMA)
        _, b, *_ = db.add_business({"name": "Salon", "activity": "Peluquería"}, True)
        self.bid = b["id"]
        b = db.q("SELECT * FROM businesses WHERE id=?", (self.bid,))[0]
        self.content = sitebuilder.default_content(b, [
            {"slot": x, "file": x + ".jpg", "illustrative": True, "credit": "", "caption": x}
            for x in ("portada", "g1", "g2", "g3")
        ])
        self.save()

    def save(self):
        self.version = sitebuilder.save_site(self.bid, self.content, "test")

    def approve(self, **kw):
        return sitebuilder.confirmar_exportacion(self.bid, dict({
            "version": self.version, "datos_confirmados": True, "modo_reserva": "sin_reservas",
        }, **kw))

    def export(self, final=False):
        with zipfile.ZipFile(io.BytesIO(sitebuilder.export_zip(self.bid, final=final))) as z:
            return z.read("index.html").decode(), z.read("LEEME.txt").decode()

    def test_gate_offline_draft_and_local_preview(self):
        with self.assertRaises(ValueError):
            self.export(final=True)
        for kwargs in ({"version": self.version - 1}, {"datos_confirmados": "sí"}, {"modo_reserva": "google"}):
            with self.assertRaises(ValueError):
                self.approve(**kwargs)
        page, readme = self.export()
        self.assertIn("BORRADOR DE DEMOSTRACIÓN", page)
        self.assertIn("noindex,nofollow", page)
        self.assertIn("No publicar", readme)
        self.assertNotIn("<script>", page)
        self.assertNotIn('id="reservar"', page)
        self.assertNotIn("127.0.0.1", readme)
        with patch("bieleo.booking.mode_for", return_value="google"):
            local = sitebuilder.render_served(self.bid)
        self.assertIn("calendario privado de pruebas", local)
        self.assertIn("/api/public/", local)

    def test_confirmation_only_for_current_snapshot_and_no_booking(self):
        self.content["hero"]["sub"] = "Tu peluquería en Barcelona. Reserva tu hueco en un minuto."
        self.save()
        self.assertTrue(self.approve()["puede_exportar"])
        page, readme = self.export(final=True)
        self.assertIn("no ofrece reservas online", readme)
        self.assertNotIn("Reserva tu hueco", page)
        self.assertNotIn("/api/public/", page)
        self.assertNotIn("<script>", page)
        self.assertNotIn("BORRADOR DE DEMOSTRACIÓN", page)
        self.content["services"][0]["price"] += 1
        self.save()
        self.assertFalse(sitebuilder.estado_exportacion(self.bid)["puede_exportar"])
        with self.assertRaises(ValueError):
            self.export(final=True)
        sitebuilder.restore(self.bid, self.version - 1)
        self.assertFalse(sitebuilder.estado_exportacion(self.bid)["puede_exportar"])

    def test_requires_matching_actual_booking_and_revokes_when_removed(self):
        link = "https://booksy.com/es-es/salon?ref=web&x=y"
        for state in ("enlace_visible", "online"):
            completar.guardar(self.bid, {"fuente": "https://negocio.example/", "estado_reserva": state, "reserva": link})
            wrong = link if state == "enlace_visible" else "https://wrong.example/"
            with self.assertRaises(ValueError):
                self.approve(modo_reserva="enlace_publico", enlace_reserva=wrong)
        self.assertEqual(sitebuilder.estado_exportacion(self.bid)["enlace_reserva"], link)
        self.approve(modo_reserva="enlace_publico", enlace_reserva=link)
        page, readme = self.export(final=True)
        self.assertIn('href="https://booksy.com/es-es/salon?ref=web&amp;x=y"', page)
        self.assertIn("proveedor público aprobado", readme)
        self.assertNotIn("<script>", page)
        completar.guardar(self.bid, {"fuente": "https://negocio.example/", "estado_reserva": "sin_revisar"})
        self.assertFalse(sitebuilder.estado_exportacion(self.bid)["puede_exportar"])
        with self.assertRaises(ValueError):
            self.export(final=True)
