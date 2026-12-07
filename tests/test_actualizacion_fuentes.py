import io
import unittest
from unittest.mock import patch
from bieleo import completar, db, overture, radar
from tests.test_fase3 import Base

CSV = ("id_overture,nombre,categoria,categoria_detallada,direccion,municipio,latitud,longitud,edicion_overture,estado_actividad,web\n"
       "one,Una Pelu,personal_or_beauty_service,hair_salon,Carrer Example 1,Barcelona,41.42,2.17,2026-11-18.0,open,https://pelu.example\n"
       "two,Cerrada,personal_or_beauty_service,hair_salon,Carrer Example 2,Barcelona,41.42,2.17,2026-11-18.0,permanently_closed,\n")

class TestFuentesNuevas(Base):
    def test_overture_importa_dos_veces_y_filtra_cerrados(self):
        self.assertEqual(overture._leer(io.StringIO(CSV)), 2)
        self.assertEqual(overture._leer(io.StringIO(CSV)), 2)
        rows = radar.search("", "Peluquería", ("overture",))["resultados"]
        self.assertEqual([x["osm_ref"] for x in rows], ["overture/one"])
        self.assertEqual(overture.estado()["edicion"], "2026-11-18.0")
        with self.assertRaises(ValueError):
            overture._leer(io.StringIO(CSV.splitlines()[0] + "\n"))
        self.assertEqual(overture.estado()["filas"], 2)

    def test_analiza_solo_fuente_y_distingue_enlace_de_reserva(self):
        html = """<a href='https://booksy.com/perfil'>Reservar cita</a>
        <script type='application/ld+json'>{"hasOfferCatalog":{"@type":"OfferCatalog","itemListElement":
        [{"@type":"Offer","price":"25","priceCurrency":"EUR","itemOffered":{"name":"Corte"}}]},
        "openingHours":["Mo-Fr 09:00-18:00"]}</script>"""
        v = completar.analizar("https://pelu.example/", html)
        self.assertEqual((v["estado_reserva"],v["proveedor"],v["servicios"],v["horarios"]),
                         ("enlace_visible","Booksy",["Corte · 25 EUR"],["Mo-Fr 09:00-18:00"]))
        self.assertFalse(completar.analizar("https://pelu.example/", "<a href='tel:123'>Llamar</a>")["reserva"])
        self.assertFalse(completar.url_publica("http://127.0.0.1/"))
        with patch("bieleo.completar.socket.getaddrinfo",return_value=[(0,0,0,"",("127.0.0.1",443))]):
            with self.assertRaises(ValueError):
                completar.descargar("https://publico.example/")
        with patch("bieleo.completar._peticion") as net:
            self.assertIn("error", completar.revisar("https://booksy.com/profile"))
            net.assert_not_called()
        with patch("bieleo.completar._peticion",return_value=(200,"text/plain","","User-agent: *\nDisallow: /")) as net:
            self.assertIn("error", completar.revisar("https://pelu.example/"))
            self.assertEqual(net.call_count,1)

    def test_revision_no_crea_negocio_y_guardado_por_separado(self):
        with patch("bieleo.completar.descargar",return_value=("https://pelu.example/","<html></html>")):
            completar.revisar("https://pelu.example/")
        self.assertEqual(db.q("SELECT COUNT(*) n FROM ficha_publica")[0]["n"],0)
        code, result = db.add_business({"name":"Prueba Pelu"})
        bid = result["id"]
        with self.assertRaises(ValueError):
            completar.guardar(bid,{"estado_reserva":"online","fuente":"https://pelu.example"})
        v = completar.guardar(bid,{"fuente":"https://pelu.example","estado_reserva":"solo_telefono","servicios":"Corte"})
        self.assertEqual(completar.leer(bid),v)
        self.assertEqual(db.q("SELECT web_status FROM businesses WHERE id=?",(bid,))[0]["web_status"],"sin_comprobar")
