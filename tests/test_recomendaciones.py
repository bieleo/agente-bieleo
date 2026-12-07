from bieleo import completar, db, oportunidades, recomendaciones
from tests.test_fase3 import Base


class TestRecomendaciones(Base):
    def negocio(self, name="Salón de prueba"):
        return db.add_business({"name": name, "activity": "Peluquería"}, True)[1]["id"]

    def test_sin_datos_se_comprueba_y_no_se_deduce_ausencia(self):
        regla = oportunidades.clasificar({"web_url": "https://salon.example"})["recomendacion"]
        self.assertEqual(regla["accion"], "comprobar_primero")
        self.assertFalse(regla["manual"])
        self.assertTrue(regla["editable"])

    def test_si_ya_reserva_en_booksy_preserva_enlace(self):
        bid = self.negocio()
        completar.guardar(bid, {"estado_web": "no_localizada", "estado_reserva": "online",
                                "fuente": "https://booksy.com/ejemplo", "reserva": "https://booksy.com/ejemplo"})
        regla = recomendaciones.leer(bid)
        self.assertEqual(regla["accion"], "web_con_reserva_actual")
        self.assertIn("Booksy", regla["texto"])
        self.assertIn("mantenga", regla["texto"])

    def test_solo_telefono_no_descarta_otros_canales(self):
        regla = oportunidades.clasificar({}, {"estado_reserva": "solo_telefono"})["recomendacion"]
        self.assertEqual(regla["accion"], "citas_online")
        self.assertIn("ficha consultada", regla["motivo"])
        self.assertIn("No descarta", regla["motivo"])

    def test_enlace_detectado_no_equivale_a_reserva_verificada(self):
        regla = oportunidades.clasificar({}, {"estado_web": "no_localizada", "estado_reserva": "enlace_visible",
                                             "reserva": "https://booksy.com/ejemplo"})["recomendacion"]
        self.assertEqual(regla["accion"], "comprobar_reserva")
        self.assertIn("no se ha verificado", regla["motivo"])

    def test_edicion_aislada_consistente_en_radar_y_borrado_restaura(self):
        bid, otro = self.negocio(), self.negocio("Otro negocio")
        editada = recomendaciones.guardar(bid, "Revisar el catálogo con el negocio.")
        self.assertTrue(editada["manual"])
        self.assertFalse(recomendaciones.leer(otro)["manual"])
        items = oportunidades.aplicar([{"guardado": bid}, {"guardado": otro}])
        self.assertEqual(items[0]["oportunidad"]["recomendacion"], editada)
        self.assertFalse(items[1]["oportunidad"]["recomendacion"]["manual"])
        for invalido in (None, {}, "x" * 501):
            with self.assertRaises(ValueError):
                recomendaciones.guardar(bid, invalido)
        self.assertEqual(recomendaciones.leer(bid), editada)
        self.assertFalse(recomendaciones.guardar(bid, "   ")["manual"])
        self.assertEqual(recomendaciones.leer(bid)["accion"], "comprobar_primero")
