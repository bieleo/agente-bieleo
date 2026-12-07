import time
from unittest.mock import patch
from bieleo import db, revisiones
from tests.test_fase3 import Base

class TestLoteCandidatas(Base):
    def esperar(self):
        fin = time.monotonic() + 4
        while time.monotonic() < fin:
            v = revisiones.estado()
            if v.get("estado") == "terminado":
                return v
            time.sleep(.025)
        self.fail("No terminó el lote de prueba")

    def test_busqueda_opt_in_no_es_verificacion(self):
        fixtures = [{"ref":"overture/uno","nombre":"Ángel of Light","direccion":"Passeig de Maragall 215"}]
        data = {"estado":"candidatas","candidatas":[{"coincidencia":"conflicto_direccion","url":"https://booksy.com/ejemplo","tipo":"reservas"}]}
        with patch("bieleo.web_candidatas.buscar",return_value=data) as buscar:
            revisiones.iniciar(fixtures)
            self.assertEqual(self.esperar()["items"][0]["estado"],"sin_web")
            buscar.assert_not_called()
            revisiones.iniciar(fixtures, buscar_pendientes=True)
            out = self.esperar()["items"][0]
            self.assertEqual(out["estado"],"candidatas")
            self.assertEqual(out["busqueda_web"],data)
            buscar.assert_called_once_with("Ángel of Light","Passeig de Maragall 215")
        self.assertEqual(db.q("SELECT * FROM businesses"),[])
        self.assertEqual(db.q("SELECT * FROM radar_revision_web"),[])
