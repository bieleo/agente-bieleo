import base64, json, tempfile, threading, time, unittest, urllib.request
from pathlib import Path
from datetime import date, timedelta
from bieleo import db, agents, booking, sitebuilder, images, server

PNG = base64.b64encode(bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63fcffff3f0300050001ff6d8a3a0c0000000049454e44ae426082")).decode()


def day():
    d = date.today() + timedelta(days=1)
    while d.weekday() == 6:
        d += timedelta(days=1)
    return d.isoformat()


def wait(bid):
    for _ in range(100):
        r = agents.runs(bid)
        if not any(t["status"] in ("pendiente", "trabajando") for t in r["tasks"]):
            return r
        time.sleep(0.05)
    raise AssertionError("timeout")


def st(r):
    return {t["key"]: t["status"] for t in r["tasks"]}


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DATA = Path(self.tmp.name)
        db.init()
        agents.PACE = 0

    def tearDown(self):
        self.tmp.cleanup()

    def pelu(self, name="Peluquería Lola", phone="931234567"):
        return db.add_business({"name": name, "activity": "Peluquería", "neighborhood": "Gràcia", "phone": phone}, True)[1]["id"]

    def web(self, bid):
        agents.request_web(bid)
        return wait(bid)

    def test_recorrido_normal(self):
        bid = self.pelu()
        r = self.web(bid)
        self.assertEqual(set(st(r).values()), {"hecha"})
        page = sitebuilder.render_served(bid)
        self.assertIn("imagen ilustrativa".lower(), page.lower())
        self.assertIn("SIMULACIÓN", page)
        rel = images.save_photo(bid, "foto.png", PNG)
        v = sitebuilder.replace_image(bid, "gallery.0", rel)
        s = sitebuilder.get_site(bid)
        self.assertEqual((v, s["content"]["gallery"][0]["image"], s["content"]["gallery"][0]["illustrative"]), (2, rel, False))
        sitebuilder.edit(bid, {"hero.headline": "Lola Hair", "services.0.price": "30"})
        self.assertEqual(sitebuilder.get_site(bid)["version"], 3)
        sitebuilder.restore(bid, 1)
        self.assertNotEqual(sitebuilder.get_site(bid)["content"]["hero"]["headline"], "Lola Hair")
        d = day()
        hs = booking.slots(bid, d, "Corte hombre")
        self.assertTrue(hs)
        code, res = booking.book(bid, dict(consent=True, request_id="a1", name="Ana", phone="600111222", service="Corte hombre", date=d, time=hs[0]))
        self.assertEqual((code, res["ok"]), (200, True))
        code, res2 = booking.book(bid, dict(consent=True, request_id="a1", name="Ana", phone="600111222", service="Corte hombre", date=d, time=hs[0]))
        self.assertTrue(res2["repeated"])
        self.assertEqual(len(booking.list_bookings(bid)), 1)
        code, res3 = booking.book(bid, dict(consent=True, request_id="b2", name="Bea", phone="600333444", service="Corte hombre", date=d, time=hs[0]))
        self.assertEqual(code, 409)
        self.assertNotIn(hs[0], booking.slots(bid, d, "Corte hombre"))

    def test_fallo_y_reanudacion(self):
        bid = self.pelu()
        db.set_setting("sim_task_fail", "webs")
        r = self.web(bid)
        self.assertEqual(st(r), {"ficha": "hecha", "imagenes": "hecha", "web": "fallida", "interfaz": "omitida", "legal": "omitida", "calidad": "omitida"})
        img_before = [t["result"] for t in r["tasks"] if t["key"] == "imagenes"]
        agents.resume(r["run_id"])
        r = wait(bid)
        self.assertEqual(set(st(r).values()), {"hecha"})
        self.assertEqual([t["result"] for t in r["tasks"] if t["key"] == "imagenes"], img_before)

    def test_telefono_no_bloquea_borrador(self):
        bid = db.add_business({"name": "Sin teléfono", "activity": "Peluquería"}, True)[1]["id"]
        r = self.web(bid)
        self.assertEqual(set(st(r).values()), {"hecha"})
        self.assertIn("contacto", [x["campo"] for x in r["tasks"][0]["handoff"]["pendientes"]])
        self.assertNotIn('href="tel:"', sitebuilder.render_served(bid))

    def test_agenda_caida_no_confirma(self):
        bid = self.pelu()
        self.web(bid)
        d = day()
        h = booking.slots(bid, d, "Peinado")[0]
        db.set_setting("sim_cal_fail", "1")
        p = dict(consent=True, request_id="z9", name="Zoe", phone="600555666", service="Peinado", date=d, time=h)
        code, res = booking.book(bid, p)
        self.assertEqual(code, 503)
        self.assertEqual(booking.list_bookings(bid), [])
        db.set_setting("sim_cal_fail", "")
        self.assertEqual(booking.book(bid, p)[0], 200)
        self.assertEqual(len(booking.list_bookings(bid)), 1)

    def test_concurrencia_un_solo_ganador(self):
        bid = self.pelu()
        self.web(bid)
        d = day()
        h = booking.slots(bid, d, "Peinado")[0]
        out = []
        ts = [threading.Thread(target=lambda i=i: out.append(booking.book(bid, dict(consent=True, request_id="k%d" % i, name="N%d" % i, phone="60000000%d" % i, service="Peinado", date=d, time=h))[0])) for i in range(6)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(sorted(out), [200] + [409] * 5)

    def test_datos_separados_y_duplicados(self):
        a, b = self.pelu("Uno", "931000001"), self.pelu("Dos", "931000002")
        self.web(a); self.web(b)
        d = day()
        h = booking.slots(a, d, "Peinado")[0]
        booking.book(a, dict(consent=True, request_id="x", name="Ana", phone="600111222", service="Peinado", date=d, time=h))
        self.assertIn(h, booking.slots(b, d, "Peinado"))
        self.assertEqual(db.add_business({"name": "uno"})[0], 409)
        self.assertEqual(db.add_business({"name": "Otro", "phone": "93 100 00 02"})[0], 409)
        db.delete_business(a)
        self.assertEqual(db.q("SELECT * FROM bookings WHERE business_id=?", (a,)), [])
        self.assertTrue(sitebuilder.get_site(b))

    def test_http(self):
        srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        bid = self.pelu()
        self.web(bid)
        g = lambda p: urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, p))
        self.assertIn(b"Agente Bieleo", g("/").read())
        self.assertIn(b'id="reservar"', g("/site/%d" % bid).read())
        portada = sitebuilder.get_site(bid)["content"]["hero"]["image"]
        self.assertEqual(g("/media/%d/%s" % (bid, portada)).status, 200)
        with self.assertRaises(urllib.error.HTTPError) as e:
            g("/media/%d/..%%2f..%%2fbieleo.db" % bid)
        self.assertEqual(e.exception.code, 404)
        rq = urllib.request.Request("http://127.0.0.1:%d/api/businesses/%d" % (port, bid), method="DELETE")
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(rq)
        self.assertEqual(e.exception.code, 400)
        rq = urllib.request.Request("http://127.0.0.1:%d/api/settings" % port, data=b"{}", method="POST", headers={"Origin": "http://evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(rq)
        self.assertEqual(e.exception.code, 403)
        self.assertTrue(len(g("/api/businesses/%d/export" % bid).read()) > 500)
        srv.shutdown()


if __name__ == "__main__":
    unittest.main()
