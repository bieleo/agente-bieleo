from bieleo import db, radar
from tests.test_fase3 import Base


RAMBLA = "Rambla de Catalunya 16, 08007 Barcelona"
PLAZA = "Plaça de Catalunya 14, 08002 Barcelona"
SHARED_PHONE = "930001122"


def llongueras(ref, address="", **override):
    item = {"osm_ref": ref, "address": address, "name": "Llongueras", "phone": SHARED_PHONE,
            "lat": 41.3887, "lon": 2.1701, "fuente": "OpenStreetMap", "email": "", "web_url": "",
            "web_status": "sin_comprobar", "web_nota": "", "sources": {}}
    item.update(override)
    return item


class TestSucursales(Base):
    def guardar(self, item):
        return db.add_business(item, force=True)[1]["id"]

    def test_llongueras_mismo_nombre_y_centralita_no_abren_otra_ficha(self):
        primera = llongueras("node/1", RAMBLA)
        otra = llongueras("node/2", PLAZA)
        uno = self.guardar(primera)
        self.assertIsNone(radar.mark_saved([otra])[0]["guardado"])
        self.assertEqual(db.add_business(otra)[0], 409)
        dos = self.guardar(otra)
        r = radar.mark_saved([primera, otra, llongueras("overture/a", "Pza. de Catalunya, 14", fuente="Overture Places")])
        self.assertEqual([x["guardado"] for x in r], [uno, dos, dos])

    def test_misma_calle_otro_portal_impide_enlace_aunque_coordenadas_solapen(self):
        self.guardar(llongueras("node/1", RAMBLA))
        otra = llongueras("overture/b", "Rambla de Catalunya 18", fuente="Overture Places")
        self.assertIsNone(radar.mark_saved([otra])[0]["guardado"])
        actual = llongueras("node/1", "Rambla de Catalunya 18")
        self.assertIsNone(radar.mark_saved([actual])[0]["guardado"])

    def test_exacta_prioritaria_y_no_si_referencia_duplicada(self):
        primero = self.guardar(llongueras("node/8", RAMBLA))
        self.guardar(llongueras("overture/d", RAMBLA))
        mismo = llongueras("node/8", "Rambla de Catalunya", name="Nombre actualizado")
        self.assertEqual(radar.mark_saved([mismo])[0]["guardado"], primero)
        self.guardar(llongueras("node/8", RAMBLA, name="Duplicado anterior"))
        self.assertIsNone(radar.mark_saved([mismo])[0]["guardado"])
        self.assertIsNone(radar.mark_saved([llongueras("node/9", RAMBLA)])[0]["guardado"])

    def test_normaliza_calle_y_portal_pero_no_marca_sin_pruebas(self):
        uno = self.guardar(llongueras("node/1", RAMBLA, lat=None, lon=None))
        otros = [
            llongueras("way/9", "RBLA. de Catalunya, 16, 08007 Barcelona", lat=None, lon=None),
            llongueras("way/10", "Rambla de Catalunya", lat=None, lon=None),
            llongueras("way/11", "Rambla de Catalunya 16A", lat=None, lon=None),
            llongueras("way/12", "Rambla de Catalunya 16, Mataró", lat=41.54, lon=2.44),
            llongueras("way/13", "Rambla de Catalunya 16", name="Otra empresa", lat=None, lon=None),
        ]
        self.assertEqual([x["guardado"] for x in radar.mark_saved(otros)], [uno, None, None, None, None])

    def test_coordenadas_sirven_si_no_hay_conflicto_ni_ambiguedad(self):
        uno = self.guardar(llongueras("node/1", RAMBLA))
        coord = llongueras("way/2", "", lat=41.38871)
        self.assertEqual(radar.mark_saved([coord])[0]["guardado"], uno)
        self.guardar(llongueras("node/3", PLAZA))
        self.assertIsNone(radar.mark_saved([coord])[0]["guardado"])

    def test_no_confunde_referencia_de_fila_de_importacion(self):
        self.guardar(llongueras("censo/9", "", lat=None, lon=None))
        otra = llongueras("censo/9", "", name="Otra peluquería", lat=None, lon=None)
        self.assertIsNone(radar.mark_saved([otra])[0]["guardado"])

    def test_fusion_no_mezcla_sucursales_y_conserva_referencia_confirmada(self):
        osm = llongueras("node/1", RAMBLA)
        plaza = llongueras("overture/p", PLAZA, fuente="Overture Places", web_url="https://otro.example")
        rambla = llongueras("overture/r", "Rbla. Catalunya, 16", fuente="Overture Places", web_url="https://rambla.example")
        bid = self.guardar(rambla)
        lugares = radar.fusionar([osm], [plaza, rambla])
        self.assertEqual(len(lugares), 2)
        self.assertEqual((osm["web_url"], osm["refs_fuente"]), ("https://rambla.example", ["overture/r"]))
        self.assertEqual([x["guardado"] for x in radar.mark_saved(lugares)], [bid, None])
