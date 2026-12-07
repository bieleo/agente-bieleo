"""Comercial reutiliza la evidencia del mismo negocio sin cruzar sucursales."""
from unittest.mock import patch
from bieleo import completar, db, herramientas, llm
from tests.test_fase3 import Base


class TestHandoffComercial(Base):
    def test_used_before_web_and_per_business(self):
        a = db.add_business(dict(name="Taller Roda", address="Carrer Prova 8"), True)[1]["id"]
        b = db.add_business(dict(name="Taller Roda", address="Carrer Prova 9"), True)[1]["id"]
        completar.guardar(a, {"tipo_fuente": "negocio", "confirmar_fuente_negocio": True,
                             "servicios": "Alineado de ruedas\nCambio de frenos",
                             "estado_reserva": "online", "reserva": "https://taller.example/cita"})
        with patch.object(llm, "disponible", return_value=False):
            uno = herramientas.preparar_propuesta(a)["texto"]
            dos = herramientas.preparar_propuesta(b)["texto"]
        self.assertIn("Alineado de ruedas", uno)
        self.assertIn("sin cambiar vuestro sistema", uno)
        self.assertNotIn("Alineado de ruedas", dos)
        self.assertNotIn("Ya tenéis un enlace", dos)
