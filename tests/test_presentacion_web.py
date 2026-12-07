from bieleo import db, demo_privada, sitebuilder
from tests.test_fase3 import Base


class TestPresentacionWeb(Base):
    def negocio(self, actividad):
        b = db.add_business({"name": "Ejemplo <Bieleo>", "activity": actividad,
                             "address": "Calle de Pruebas 1", "phone": "+34 900 000 000"}, True)[1]
        return b["id"], db.q("SELECT * FROM businesses WHERE id=?", (b["id"],))[0]

    def test_demo_sin_fotos_ni_servicios_sigue_siendo_una_pagina(self):
        bid, _ = self.negocio("Peluquería")
        self.assertEqual(demo_privada.preparar(bid)["servicios"], [])
        page = demo_privada.render(bid)
        for part in ('visual--abstract', 'id="servicios"', "Idea por confirmar",
                     'id="contacto"', "Calle de Pruebas 1", 'href="tel:+34900000000"'):
            self.assertIn(part, page)
        self.assertNotIn("<img", page)
        self.assertNotIn("<script", page)

    def test_taller_sin_fotos_exporta_sin_galeria_vacia_ni_servicios_inventados(self):
        bid, b = self.negocio("Taller mecánico")
        c = sitebuilder.default_content(b, [], {})
        draft = sitebuilder.render(bid, c, "media/", export="borrador")
        self.assertIn("Mantenimiento", draft)
        self.assertNotIn('id="galeria"', draft)
        self.assertNotIn("<img", draft)
        self.assertNotIn("Peinado", draft)
        final = sitebuilder.render(bid, c, "media/", export="final")
        self.assertNotIn("Mantenimiento", final)
        self.assertNotIn("Idea por confirmar", final)
        self.assertNotIn("<script", final)

    def test_fotos_y_creditos_se_muestran_con_escape(self):
        bid, b = self.negocio("Floristería")
        photo = {"file": "authorized/foto bonita.png", "credit": "Autor & negocio", "caption": "Portada <local>"}
        c = sitebuilder.default_content(b, [dict(photo, slot="portada"), dict(photo, slot="g1")])
        page = sitebuilder.render(bid, c, "media/", export="borrador")
        self.assertIn('id="galeria"', page)
        self.assertIn('src="media/authorized/foto%20bonita.png"', page)
        self.assertIn('alt="Portada &lt;local&gt;"', page)
        self.assertIn('Autor &amp; negocio', page)

    def test_demo_reutiliza_solo_fotos_autorizadas_del_negocio(self):
        bid, _ = self.negocio("Floristería")
        demo_privada.preparar(bid)
        other = db.DATA / "media" / str(bid + 1) / "authorized"
        other.mkdir(parents=True)
        (other / "externa.png").write_bytes(b"externa")
        self.assertNotIn('data:image/png;base64,', demo_privada.render(bid))
        authorized = db.DATA / "media" / str(bid) / "authorized"
        authorized.mkdir(parents=True)
        (authorized / "autorizada.png").write_bytes(b"photo-fixture")
        self.assertIn('data:image/png;base64,cGhvdG8tZml4dHVyZQ==', demo_privada.render(bid))
