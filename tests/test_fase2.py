import json, tempfile, unittest
from pathlib import Path
from datetime import date, timedelta
from bieleo import db, agents, booking, sitebuilder, radar, learn, herramientas
from tests.test_flow import day, wait, st

NOM = json.dumps([{"lat": "41.40", "lon": "2.16", "boundingbox": ["41.39", "41.41", "2.15", "2.17"], "display_name": "Gràcia, Barcelona"}])
OVP = json.dumps({"elements": [
    {"type": "node", "id": 1, "lat": 41.4, "lon": 2.16, "tags": {"name": "Pelu Marta", "phone": "+34 931 111 222", "website": "https://marta.example", "addr:street": "Carrer Verdi", "addr:housenumber": "5"}},
    {"type": "way", "id": 2, "center": {"lat": 41.401, "lon": 2.161}, "tags": {"name": "Estilistes Sol"}},
    {"type": "node", "id": 3, "lat": 41.4, "lon": 2.16, "tags": {"shop": "hairdresser"}},
]})


class R(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DATA = Path(self.tmp.name)
        db.init()
        agents.PACE = 0
        self.calls = []
        self.red_caida = False

        def fake(url, data=None, timeout=30):
            self.calls.append(url)
            if self.red_caida:
                raise OSError("sin red")
            return NOM if "nominatim" in url else OVP
        radar.http = fake

    def tearDown(self):
        self.tmp.cleanup()

    def pelu(self, name, phone):
        return db.add_business({"name": name, "activity": "Peluquería", "phone": phone}, True)[1]["id"]

    def web(self, bid):
        agents.request_web(bid)
        return wait(bid)

    def test_radar_fuentes_y_ausencias(self):
        r = radar.search("Gràcia", "Peluquería")
        a, b = r["resultados"]
        self.assertEqual((len(r["resultados"]), a["web_status"], b["web_status"]), (2, "encontrada", "sin_comprobar"))
        self.assertIn("NO significa", b["web_nota"])
        self.assertEqual(a["sources"]["phone"]["fuente"], "OpenStreetMap")
        self.assertTrue(a["sources"]["name"]["url"].endswith("node/1"))
        self.assertEqual(a["neighborhood"], "")  # no confundir distrito con barrio
        self.assertEqual(r["ambito"]["tipo"], "distrito")
        self.assertNotIn("email", a["sources"])
        n = len(self.calls)
        radar.search("Gràcia", "Peluquería")
        self.assertEqual(len(self.calls), n)  # caché

    def test_radar_guardado_y_duplicado(self):
        a = radar.search("Gràcia", "Peluquería")["resultados"][0]
        code, res = db.add_business(dict(a, activity="Peluquería"))
        self.assertEqual(code, 200)
        r2 = radar.search("Gràcia", "Peluquería")["resultados"]
        self.assertEqual(r2[0]["guardado"], res["id"])
        self.assertIsNone(r2[1]["guardado"])
        self.assertEqual(db.add_business(dict(a))[0], 409)
        full = db.get_full(res["id"])
        self.assertEqual(json.loads(db.q("SELECT sources FROM businesses WHERE id=?", (res["id"],))[0]["sources"])["phone"]["fuente"], "OpenStreetMap")
        self.assertEqual(full["stage"], "nuevo")

    def test_radar_fallos_explicados(self):
        self.red_caida = True
        with self.assertRaises(radar.RadarError) as e:
            radar.search("Gràcia", "Peluquería")
        self.assertIn("servidores públicos de OpenStreetMap", str(e.exception))
        self.red_caida = False
        radar.http = lambda url, data=None, timeout=30: "[]"
        with self.assertRaises(radar.RadarError) as e:
            radar.search("Narnia", "Peluquería")
        self.assertIn("No encuentro", str(e.exception))
        radar.http = lambda url, data=None, timeout=30: json.dumps([{"lat": "48.8", "lon": "2.3", "boundingbox": ["48", "49", "2", "3"]}])
        with self.assertRaises(radar.RadarError):
            radar.search("París", "Peluquería")

    def test_web_check_no_inventa(self):
        bid = self.pelu("Sin web", "931000009")
        self.assertEqual(radar.check_web(bid)["estado"], "sin_comprobar")
        db.update_business(bid, {"web_url": "ejemplo.invalid"})
        radar.http_status = lambda u: 200
        self.assertEqual(radar.check_web(bid)["estado"], "encontrada")
        bid2 = self.pelu("Caída", "931000010")
        db.update_business(bid2, {"web_url": "x.invalid"})
        def boom(u): raise OSError()
        radar.http_status = boom
        self.assertEqual(radar.check_web(bid2)["estado"], "sin_comprobar")
        self.assertEqual(db.get_full(bid2)["web_status"], "sin_comprobar")

    def test_aprendizajes_ciclo_y_separacion(self):
        a, b = self.pelu("Lola Hair", "931000001"), self.pelu("Marta Style", "931000002")
        self.web(a); self.web(b)
        sitebuilder.edit(a, {"services.1.price": "18", "brand.primary": "#112244", "contact.address": "Carrer Falsa 1"})
        pend = [l for l in learn.listing() if l["status"] == "propuesta"]
        self.assertEqual(len(pend), 3)
        for l in pend:
            learn.decide(l["id"], "aprobada", promote=(l["path"] == "services.1.price"))
        r = self.web(a)
        res = {t["key"]: t for t in r["tasks"]}["web"]["result"]
        self.assertTrue(any("brand.primary" in x for x in res["aprendizajes_aplicados"]))
        self.assertEqual(sitebuilder.get_site(a)["content"]["brand"]["primary"], "#112244")
        # el negocio B solo hereda lo promovido al sector (precio), no el color ni la dirección de A
        self.web(b)
        cb = sitebuilder.get_site(b)["content"]
        self.assertEqual(cb["services"][1]["price"], 18)
        self.assertNotEqual(cb["brand"]["primary"], "#112244")
        self.assertNotEqual(cb["contact"]["address"], "Carrer Falsa 1")
        # rechazado no vuelve a proponerse
        sitebuilder.edit(b, {"hero.sub": "Texto nuevo"})
        lid = [l for l in learn.listing() if l["path"] == "hero.sub"][0]["id"]
        learn.decide(lid, "rechazada")
        sitebuilder.edit(b, {"hero.sub": "Texto nuevo"})
        self.assertEqual([l["status"] for l in learn.listing() if l["path"] == "hero.sub"], ["rechazada"])

    def test_privacidad_no_comparte_datos_de_cliente(self):
        a = self.pelu("Lola Hair", "931000001")
        self.pelu("Otro Cliente", "931000002")
        self.web(a)
        lid = learn.propose("webs", a, "booking.button", "Reserva en Otro Cliente", "x")
        with self.assertRaises(learn.PrivacyError):
            learn.decide(lid, "aprobada", promote=True)
        lid2 = learn.propose("webs", a, "contact.address", "Calle X", "x")
        with self.assertRaises(learn.PrivacyError):
            learn.decide(lid2, "aprobada", promote=True)

    def test_interfaz_y_legal_independientes(self):
        bid = self.pelu("Lola Hair", "931000001")
        db.set_setting("sim_task_fail", "interfaz")
        r = self.web(bid)
        s = st(r)
        self.assertEqual((s["web"], s["interfaz"], s["legal"], s["calidad"]), ("hecha", "fallida", "hecha", "hecha"))
        agents.resume(r["run_id"])
        r = wait(bid)
        self.assertEqual(set(st(r).values()), {"hecha"})
        legal = {t["key"]: t for t in r["tasks"]}["legal"]["result"]
        self.assertTrue(any("NIF" in a for a in legal["avisos"]))

    def test_contraste(self):
        self.assertGreater(herramientas.contrast("#000000"), 20)
        self.assertLess(herramientas.contrast("#ffff00"), 3)
        bid = self.pelu("Lola Hair", "931000001")
        self.web(bid)
        sitebuilder.edit(bid, {"brand.primary": "#ffff00"})
        page = sitebuilder.render_served(bid)
        self.assertIn("--p:#ffff00", page)
        self.assertIn("background:#24201e;color:#fff", page)
        contrastes = herramientas.revisar_interfaz(bid)["checks"]
        self.assertTrue(next(x["ok"] for x in contrastes if "contraste" in x["name"]))

    def test_reservas_consentimiento_y_cancelar(self):
        bid = self.pelu("Lola Hair", "931000001")
        self.web(bid)
        d = day()
        h = booking.slots(bid, d, "Peinado")[0]
        p = dict(request_id="c1", name="Ana", phone="600111222", service="Peinado", date=d, time=h)
        self.assertEqual(booking.book(bid, p)[0], 400)
        p["consent"] = True
        code, res = booking.book(bid, p)
        self.assertEqual(code, 200)
        self.assertNotIn(h, booking.slots(bid, d, "Peinado"))
        booking.cancel(bid, res["booking"]["id"])
        self.assertIn(h, booking.slots(bid, d, "Peinado"))
        self.assertEqual(booking.book(bid, p)[0], 409)  # misma solicitud cancelada
        p["request_id"] = "c2"
        self.assertEqual(booking.book(bid, p)[0], 200)

    def test_comercial_legal_analista_copia(self):
        bid = self.pelu("Lola Hair", "931000001")
        db.update_business(bid, {"email": "lola@example.com"})
        self.web(bid)
        t = herramientas.preparar_propuesta(bid)["texto"]
        self.assertIn("BORRADOR", t)
        self.assertNotIn("No he encontrado", t)  # sin_comprobar no se afirma como ausencia
        db.update_business(bid, {"web_status": "no_encontrada"})
        self.assertIn("No he encontrado", herramientas.preparar_propuesta(bid)["texto"])
        notes = db.get_full(bid)["notes"]
        self.assertTrue(any(n["kind"] == "seguimiento" and n["due"] == (date.today() + timedelta(days=7)).isoformat() for n in notes))
        temas = [p["tema"] for p in herramientas.revisar_contacto(bid)["puntos"]]
        self.assertIn("Email comercial", temas)
        rs = herramientas.resumen()
        self.assertEqual((rs["negocios"], rs["webs_hechas"]), (1, 1))
        self.assertTrue(rs["seguimientos"])
        import zipfile, io
        z = zipfile.ZipFile(io.BytesIO(herramientas.copia_seguridad()))
        self.assertIn("bieleo.db", z.namelist())
        self.assertTrue(any(n.startswith("media/") for n in z.namelist()))

    def test_migracion_bd_antigua(self):
        import sqlite3
        old = Path(self.tmp.name) / "old"
        old.mkdir()
        c = sqlite3.connect(old / "bieleo.db")
        c.executescript("CREATE TABLE businesses(id INTEGER PRIMARY KEY, name TEXT NOT NULL, activity TEXT DEFAULT '', neighborhood TEXT DEFAULT '', address TEXT DEFAULT '', phone TEXT DEFAULT '', email TEXT DEFAULT '', web_status TEXT DEFAULT 'sin_comprobar', web_url TEXT DEFAULT '', source TEXT DEFAULT 'manual', created TEXT);"
                        "CREATE TABLE notes(id INTEGER PRIMARY KEY, business_id INTEGER, kind TEXT, text TEXT, due TEXT, created TEXT); INSERT INTO businesses(name) VALUES('Viejo');")
        c.commit(); c.close()
        db.DATA = old
        db.init()
        self.assertEqual(db.get_full(1)["stage"], "nuevo")
        db.DATA = Path(self.tmp.name)


if __name__ == "__main__":
    unittest.main()
