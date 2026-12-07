import io
from unittest.mock import patch
from bieleo import completar, db, oportunidades, overture, radar
from tests.test_fase3 import Base

CSV = ("id_overture,nombre,categoria,categoria_detallada,direccion,municipio,latitud,longitud,edicion_overture,estado_actividad,web\n"
       "one,Pelu prueba,personal_or_beauty_service,hair_salon,Carrer Example 1,Barcelona,41.416,2.176,2026-11-18.0,open,https://pelu.example\n")

class TestSemaforo(Base):
    def test_sin_datos_sigue_gris(self):
        for r in ({}, {"web_url":"https://pelu.example"}, {"web_url":"https://booksy.com/solo-ficha"}):
            self.assertEqual(oportunidades.clasificar(r)["nivel"],"pendiente")

    def test_estados_opuestos_y_fuente(self):
        base={"estado_web":"no_localizada","estado_reserva":"solo_telefono","fuente":"https://ejemplo.test/","fecha":"2026-12-06"}
        alta=oportunidades.clasificar({},base)
        self.assertEqual((alta["nivel"],len(alta["motivos"]),alta["fuente"]),("alta",2,base["fuente"]))
        self.assertEqual(oportunidades.clasificar({},dict(base,estado_reserva="online"))["nivel"],"media")
        self.assertEqual(oportunidades.clasificar({},dict(base,estado_web="localizada",estado_reserva="enlace_visible"))["nivel"],"baja")
        self.assertEqual(oportunidades.clasificar({},dict(base,estado_reserva="no_localizada"))["nivel"],"media")

    def test_lectura_puntual_en_cache_sin_crm(self):
        self.assertEqual(overture._leer(io.StringIO(CSV)),1)
        def search():
            return radar.search("", "Peluquería", ("overture",), centro={"lat":41.416,"lon":2.176,"radio":500})["resultados"][0]
        self.assertEqual(search()["oportunidad"]["nivel"],"pendiente")
        items=[{"ref":"overture/one","url":"https://pelu.example"}]
        with patch("bieleo.completar.descargar",return_value=("https://pelu.example/",'<a href="https://booksy.com/perfil">Reservar cita</a>')) as cargar:
            self.assertEqual(oportunidades.revisar(items)[0]["estado"],"revisada")
            self.assertEqual(oportunidades.revisar(items)[0]["estado"],"ya_revisada")
            self.assertEqual(cargar.call_count,1)
        item=search()
        self.assertEqual(item["oportunidad"]["nivel"],"baja")
        copy=dict(item,web_url="https://otra.example/")
        self.assertEqual(oportunidades.aplicar([copy])[0]["oportunidad"]["nivel"],"pendiente")
        self.assertFalse(db.q("SELECT * FROM businesses"))
        self.assertFalse(db.q("SELECT * FROM ficha_publica"))

    def test_fallo_y_marketplace_no_se_convierten_en_carencias(self):
        with patch("bieleo.completar.revisar",return_value={"error":"no accesible"}) as read:
            self.assertEqual(oportunidades.revisar([{"ref":"node/1","url":"https://booksy.com/no"}]),[])
            read.assert_not_called()
            self.assertEqual(oportunidades.revisar([{"ref":"node/1","url":"https://web.example"}])[0]["estado"],"no_comprobada")
        self.assertFalse(db.q("SELECT * FROM radar_revision_web"))

    def test_manual_tiene_preferencia_y_valida_estados(self):
        _,out=db.add_business({"name":"Barbería uno", "osm_ref":"node/7"})
        bid=out["id"]
        with self.assertRaises(ValueError):
            completar.guardar(bid,{"estado_web":"localizada","fuente":"https://listado.example"})
        completar.guardar(bid,{"estado_web":"no_localizada","estado_reserva":"solo_telefono","fuente":"https://listado.example"})
        item={"osm_ref":"node/7","guardado":bid}
        self.assertEqual(oportunidades.aplicar([item])[0]["oportunidad"]["nivel"],"alta")
