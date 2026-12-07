"""The business flow never shares CRM data without a matching, one-time approval."""
import json
from unittest.mock import patch

from bieleo import completar, db, ocho_b, sitebuilder
from tests.test_fase3 import Base


class TestPropuestaOchoB(Base):
    def setUp(self):
        super().setUp()
        self.id = db.add_business(dict(name="Taller Norte",activity="Peluquería",phone="900230001",
                                       address="Carrer Secret 16",email="cliente@example.invalid"),True)[1]["id"]
        self.otro = db.add_business(dict(name="Negocio distinto"),True)[1]["id"]
        completar.guardar(self.id,dict(tipo_fuente="negocio",confirmar_fuente_negocio=True, servicios="Corte\nColor\nMóvil: 612345678\nEmail ejemplo@dominio.invalid", horarios="Jue 10 a 18", estado_reserva="online", reserva="https://agenda.example/reserva"))
        self.catalogo={"designs":[{"id":"8b-generated-0007"}]}
        self.brief={"sections":[{"section":"Hero","fields":[
            {"id":"title","hint":"","max":80},{"id":"t1","hint":"Headline","max":80}]},
            {"section":"Services","fields":[{"id":"t2","hint":"Service line 1 name","max":80}]}],
            "images":[{"id":"i1"}]}
        self.links={"id":"abcDE12345","preview_url":"https://mcp.8b.com/p/abcDE12345"}

    def test_preparar_no_llama_al_exterior_y_respeta_cada_negocio(self):
        with patch("bieleo.ocho_b._call") as call:
            anon = ocho_b.preparar_ficha(self.id,"muestra")
            self.assertEqual(anon["nombre"], "Demo Salón")
            p = ocho_b.preparar_ficha(self.id,"publico")
            self.assertEqual(p["nombre"], "Taller Norte")
            self.assertEqual(p["servicios"], ["Corte","Color"])
            with self.assertRaises(ValueError):
                ocho_b.generar_ficha(self.id,{"token":p["token"]})
            with self.assertRaises(ValueError):
                ocho_b.generar_ficha(self.otro,{"token":p["token"],"confirmado":True})
            call.assert_not_called()

    def test_envio_explicito_una_vez_y_no_reemplaza_la_web(self):
        p = ocho_b.preparar_ficha(self.id,"publico")
        b = db.q("SELECT * FROM businesses WHERE id=?", (self.id,))[0]
        sitebuilder.save_site(self.id,sitebuilder.default_content(b,[]),"fija")
        anterior=sitebuilder.get_site(self.id)
        with patch("bieleo.ocho_b._call",side_effect=[self.catalogo,self.brief,self.links]) as call:
            r = ocho_b.generar_ficha(self.id,{"token":p["token"],"confirmado":True,"notas":"escondidas"})
            self.assertEqual(r["estado"],"lista")
            self.assertEqual(call.call_count,3)
            cuerpo=json.dumps(call.call_args_list[-1].args[1],ensure_ascii=False)
            for x in ("Taller Norte","Corte","hair salon"):
                self.assertIn(x,cuerpo)
            for x in ("900230001","Secret","cliente@","612345678","ejemplo@","agenda.example","Jue","escondidas"):
                self.assertNotIn(x,cuerpo)
            with self.assertRaises(ValueError):
                ocho_b.generar_ficha(self.id,{"token":p["token"],"confirmado":True})
            self.assertEqual(call.call_count,3)
        self.assertEqual(sitebuilder.get_site(self.id),anterior)
        self.assertEqual(ocho_b.propuesta_ficha(self.id)["enlaces"],r["enlaces"])
        self.assertEqual(ocho_b.propuesta_ficha(self.otro),{})

    def test_cambio_o_fallo_no_reintenta_ni_sustituye_propuesta(self):
        p = ocho_b.preparar_ficha(self.id,"publico")
        db.ex("UPDATE businesses SET name=? WHERE id=?",("Otro nombre",self.id))
        with patch("bieleo.ocho_b._call") as call:
            with self.assertRaisesRegex(ValueError,"cambió"):
                ocho_b.generar_ficha(self.id,{"token":p["token"],"confirmado":True})
            call.assert_not_called()
        p = ocho_b.preparar_ficha(self.id,"muestra")
        with patch("bieleo.ocho_b._call",side_effect=[self.catalogo,self.brief,ocho_b.RemotoError("Sin red")]) as call:
            self.assertEqual(ocho_b.generar_ficha(self.id,{"token":p["token"],"confirmado":True})["estado"],"no_disponible")
            self.assertEqual(call.call_count,3)
            self.assertEqual(ocho_b.propuesta_ficha(self.id),{})
