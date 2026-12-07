import threading
import time
from unittest.mock import patch
from bieleo import db, revisiones
from tests.test_fase3 import Base

def entrada(i, url=None):
    return {"ref":"overture/negocio-%d"%i,"nombre":"Negocio %d"%i,"url":url}

def esperar(*states):
    end=time.monotonic()+3
    while time.monotonic()<end:
        s=revisiones.estado()
        if s.get("estado") in states:return s
        time.sleep(.015)
    raise AssertionError(revisiones.estado())

class TestLotes(Base):
    def test_lote_distingue_sin_web_y_fallo(self):
        with patch("bieleo.oportunidades.revisar",return_value=[{"estado":"no_comprobada"}]) as r:
            revisiones.iniciar([entrada(1),entrada(2,"https://booksy.com/solo"),entrada(3,"https://web.example")])
            s=esperar("terminado")
        self.assertEqual([x["estado"] for x in s["items"]],["sin_web","fuente_externa","no_comprobada"])
        self.assertEqual((s["procesados"],s["total"],r.call_count),(3,3,1))
        self.assertFalse(db.q("SELECT * FROM businesses"))
        with self.assertRaises(ValueError):revisiones.iniciar([entrada(i) for i in range(21)])

    def test_pausa_y_continua_sin_repetir(self):
        empezó, listo=threading.Event(),threading.Event()
        vistos=[]
        def fake(items):
            vistos.append(items[0]["ref"])
            if len(vistos)==1:
                empezó.set()
                if not listo.wait(2):raise AssertionError("lote no liberado")
            return [{"estado":"revisada"}]
        with patch("bieleo.oportunidades.revisar",fake):
            revisiones.iniciar([entrada(1,"https://uno.example"),entrada(2,"https://dos.example")])
            try:
                self.assertTrue(empezó.wait(2))
                self.assertEqual(revisiones.mandar("pausar")["estado"],"pausando")
                with self.assertRaises(ValueError):
                    revisiones.iniciar([entrada(3)])
            finally:listo.set()
            estado=esperar("pausado")
            self.assertEqual((estado["procesados"],len(vistos)),(1,1))
            revisiones.mandar("reanudar")
            self.assertEqual(esperar("terminado")["procesados"],2)
        self.assertEqual(vistos,["overture/negocio-1","overture/negocio-2"])

    def test_reconoce_interrupcion_sin_repetir_terminadas(self):
        with patch.object(revisiones,"HILO",None):
            revisiones._guardar({"id":"interrumpido","estado":"en_curso","items":[
                {**entrada(1),"estado":"revisada"},{**entrada(2),"estado":"revisando"}]})
            s=revisiones.estado()
        self.assertEqual(s["estado"],"pausado")
        self.assertEqual([r["estado"] for r in s["items"]],["revisada","pendiente"])
