import hashlib, hmac, io, json, tempfile, threading, unittest, urllib.error, urllib.parse, urllib.request, xml.dom.minidom, zipfile
from pathlib import Path
from datetime import date, timedelta
from bieleo import (agents, asistente, barrios, booking, censo, contratos, db, diagnostico, gcal, herramientas, llm, radar, secretos, server, sitebuilder, whatsapp)
from tests.test_flow import day, wait


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DATA = Path(self.tmp.name)
        db.init()
        agents.PACE = 0

    def tearDown(self):
        self.tmp.cleanup()

    def pelu(self, name="Peluquería Lola", phone="931234567"):
        bid = db.add_business({"name": name, "activity": "Peluquería", "neighborhood": "Gràcia", "phone": phone, "address": "Carrer Verdi 5"}, True)[1]["id"]
        agents.request_web(bid)
        wait(bid)
        return bid


class FakeGoogle:
    def __init__(self):
        self.events, self.calls, self.down, self.refresh_ok = {}, [], False, True

    def __call__(self, method, url, headers=None, body=None, timeout=20):
        if self.down:
            raise OSError("sin red")
        self.calls.append((method, url))
        if url == gcal.TOKEN:
            f = urllib.parse.parse_qs(body.decode())
            if f["grant_type"][0] == "refresh_token" and not self.refresh_ok:
                return 400, {"error": "invalid_grant"}
            d = {"access_token": "AT", "expires_in": 3600}
            if f["grant_type"][0] == "authorization_code":
                d["refresh_token"] = "RT"
            return 200, d
        path = urllib.parse.urlparse(url).path
        if path.endswith("/calendars") and method == "POST":
            return 200, {"id": "cal123@group.calendar.google.com"}
        if path.endswith("/events") and method == "GET":
            return 200, {"items": list(self.events.values())}
        if "/events/" in path and method == "GET":
            ev = self.events.get(path.rsplit("/", 1)[1])
            return (200, ev) if ev else (404, {})
        if path.endswith("/events") and method == "POST":
            b = json.loads(body)
            if b["id"] in self.events:
                return 409, {"error": {"message": "duplicate"}}
            self.events[b["id"]] = {"id": b["id"], "status": "confirmed", "start": {"dateTime": b["start"]["dateTime"] + "+01:00"}, "end": {"dateTime": b["end"]["dateTime"] + "+01:00"}}
            return 200, {"id": b["id"]}
        if method == "DELETE":
            if self.events.pop(path.rsplit("/", 1)[1], None) is None:
                return 404, {}
            return 204, {}
        return 404, {}


class TestGoogle(Base):
    def setUp(self):
        super().setUp()
        self.g = FakeGoogle()
        gcal.http = self.g
        gcal.guardar_cliente(json.dumps({"installed": {"client_id": "cid", "client_secret": "sec"}}))

    def conectar(self):
        url = gcal.conectar_url()
        st = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["state"][0]
        gcal.callback("CODE", st)
        return url

    def test_oauth_y_permiso_minimo(self):
        self.assertFalse(gcal.estado()["conectado"])
        url = self.conectar()
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        self.assertEqual((q["scope"][0], q["code_challenge_method"][0], q["access_type"][0]), (gcal.SCOPE, "S256", "offline"))
        self.assertTrue(gcal.estado()["conectado"])
        with self.assertRaises(gcal.GoogleError):
            gcal.callback("X", "estado-falso")
        self.assertNotIn(b"RT", (db.DATA / "secrets" / "google_tokens.bin").read_bytes().replace(b"UlQ", b""))  # no está en claro

    def test_reservas_en_google(self):
        self.conectar()
        bid = self.pelu()
        self.assertEqual(booking.mode_for(bid), "simulada")
        gcal.crear_calendario(bid)
        self.assertEqual(booking.mode_for(bid), "google")
        d = day()
        # un evento puesto a mano por el dueño en Google bloquea ese hueco
        self.g.events["manual"] = {"id": "manual", "status": "confirmed", "start": {"dateTime": d + "T10:00:00+01:00"}, "end": {"dateTime": d + "T11:00:00+01:00"}}
        self.assertNotIn("10:00", booking.slots(bid, d, "Peinado"))
        h = booking.slots(bid, d, "Peinado")[0]
        p = dict(consent=True, request_id="g1", name="Ana", phone="600111222", service="Peinado", date=d, time=h)
        code, res = booking.book(bid, p)
        self.assertEqual((code, res["simulated"]), (200, False))
        n = len(self.g.events)
        self.assertTrue(booking.book(bid, p)[1]["repeated"])
        self.assertEqual(len(self.g.events), n)
        self.assertEqual(booking.book(bid, dict(p, request_id="g2", name="Bea"))[0], 409)
        booking.cancel(bid, res["booking"]["id"])
        self.assertIn(h, booking.slots(bid, d, "Peinado"))

    def test_evento_duplicado_409_es_idempotente(self):
        self.conectar()
        bid = self.pelu()
        gcal.crear_calendario(bid)
        d = day()
        h = booking.slots(bid, d, "Peinado")[0]
        gcal.google.create_event(bid, "k", "x", d + "T" + h, d + "T" + h[:3] + "30")
        n = len(self.g.events)
        # misma clave otra vez (p. ej. un reintento): Google responde 409 y se trata como la misma cita
        self.assertEqual(gcal.google.create_event(bid, "k", "x", d + "T" + h, d + "T" + h[:3] + "30"), gcal._event_id(bid, "k"))
        self.assertEqual(len(self.g.events), n)
        # el evento existe en Google pero la app se cortó antes de anotar la reserva: el reintento la completa
        code, res = booking.book(bid, dict(consent=True, request_id="k", name="Ana", phone="600111222", service="Peinado", date=d, time=h))
        self.assertEqual(code, 200)
        self.assertEqual(len(booking.list_bookings(bid)), 1)

    def test_caida_de_google_no_confirma(self):
        self.conectar()
        bid = self.pelu()
        gcal.crear_calendario(bid)
        d = day()
        h = booking.slots(bid, d, "Peinado")[0]
        self.g.down = True
        code, res = booking.book(bid, dict(consent=True, request_id="z", name="Zoe", phone="600555666", service="Peinado", date=d, time=h))
        self.assertEqual(code, 503)
        self.assertIn("NO está confirmada", res["error"])
        self.assertEqual(booking.list_bookings(bid), [])

    def test_token_caducado_se_renueva_y_revocado_se_explica(self):
        self.conectar()
        t = json.loads(secretos.leer("google_tokens"))
        t["expires_at"] = 0
        secretos.guardar("google_tokens", json.dumps(t))
        bid = self.pelu()
        gcal.crear_calendario(bid)
        self.assertTrue(any(c[1] == gcal.TOKEN for c in self.g.calls[-3:]))
        t["expires_at"] = 0
        secretos.guardar("google_tokens", json.dumps(t))
        self.g.refresh_ok = False
        with self.assertRaises(gcal.GoogleError) as e:
            gcal.probar(bid)
        self.assertIn("7 días", str(e.exception))

    def test_desconectar(self):
        self.conectar()
        gcal.desconectar()
        self.assertFalse(gcal.estado()["conectado"])


class TestLLM(Base):
    def test_webs_con_ia_valida_y_descarta_inventos(self):
        bueno = {"headline": "Peluquería Lola en Gràcia", "sub": "Tu peluquería de barrio", "about": "Conoce esta peluquería de Gràcia y consulta sus servicios con el local."}
        resp = {"x": bueno}
        llm.http = lambda url, body, headers=None, timeout=120: {"message": {"content": "<think>pensando</think>" + json.dumps(resp["x"])}}
        llm.set_cfg("webs", {"provider": "ollama", "model": "qwen3:8b"})
        bid = self.pelu()
        c = sitebuilder.get_site(bid)["content"]
        self.assertEqual((c["hero"]["headline"], c["about"]["ia"]), ("Peluquería Lola en Gràcia", True))
        self.assertIn("<h2>Sobre nosotros</h2>", sitebuilder.render_served(bid))
        resp["x"] = dict(bueno, about="Con más de 25 años de experiencia y 3 premios.")
        agents.request_web(bid)
        r = wait(bid)
        res = {t["key"]: t for t in r["tasks"]}["web"]["result"]
        self.assertFalse(sitebuilder.get_site(bid)["content"]["about"]["ia"])
        self.assertIn("plantilla", res["ia"])

    def test_nube_bloqueada_incluso_con_permiso_antiguo(self):
        llm.set_cfg("comercial", {"provider": "openai", "model": "m", "base_url": "https://api.example.com/v1", "api_key": "K"})
        with self.assertRaises(llm.LLMError) as e:
            llm.chat("comercial", "s", "u")
        self.assertIn("nube", str(e.exception))
        seen = {}
        llm.http = lambda url, body, headers=None, timeout=120: seen.update(h=headers) or {"choices": [{"message": {"content": "hola"}}]}
        db.set_setting("allow_cloud", "1")
        with self.assertRaises(llm.LLMError):
            llm.chat("comercial", "s", "u")
        self.assertFalse(seen)
        self.assertFalse(llm.disponible("comercial"))
        self.assertEqual(secretos.leer("llm_comercial"), "K")
        with self.assertRaises(ValueError):
            llm.set_cfg("comercial", {"provider": "openai", "base_url": "http://inseguro.example.com"})

    def test_propuesta_con_ia_y_fallback(self):
        bid = self.pelu()
        llm.set_cfg("comercial", {"provider": "ollama"})
        llm.http = lambda url, body, headers=None, timeout=120: {"message": {"content": "Gracias por leernos: queremos ayudaros con reservas online en Gràcia."}}
        self.assertIn("redactado con IA", herramientas.preparar_propuesta(bid)["texto"])
        llm.http = lambda url, body, headers=None, timeout=120: {"message": {"content": "Os ofrecemos un 50% de descuento"}}
        self.assertNotIn("redactado con IA", herramientas.preparar_propuesta(bid)["texto"])
        def caida(*a, **k): raise llm.LLMError("sin IA")
        llm.http = caida
        self.assertIn("BORRADOR", herramientas.preparar_propuesta(bid)["texto"])


class TestAsistente(Base):
    def conv(self, bid, textos, cid=None):
        out = []
        for t in textos:
            r = asistente.responder(bid, t, "simulador", "prueba", cid, prueba=True)
            cid = r["conv"]
            out.append(" ".join(r["respuestas"]))
        return out, cid

    def test_informa_y_reserva(self):
        bid = self.pelu()
        d = day()
        h = booking.slots(bid, d, "Corte hombre")[0]
        o, cid = self.conv(bid, ["hola", "¿qué horario tenéis?", "¿cuánto cuesta el corte hombre?", "¿dónde estáis?", "quiero reservar un corte hombre",
                                 date.fromisoformat(d).strftime("%d/%m"), h, "Marta López", "600123456", "sí"])
        self.assertIn("asistente", o[0].lower())
        self.assertIn("Horario de prueba (no confirmado):", o[1])
        self.assertIn("10:00", o[1])
        self.assertIn("pendientes de confirmar", o[2])
        self.assertIn("Carrer Verdi 5", o[3])
        self.assertIn("reservada", o[-1])
        bk = booking.list_bookings(bid)
        self.assertEqual((len(bk), bk[0]["name"], bk[0]["start"][11:]), (1, "Marta López", h))
        self.assertNotIn(h, booking.slots(bid, d, "Corte hombre"))

    def test_no_reserva_sin_consentimiento(self):
        bid = self.pelu()
        d = day()
        h = booking.slots(bid, d, "Peinado")[0]
        o, _ = self.conv(bid, ["quiero reservar peinado", d[8:] + "/" + d[5:7], h, "Ana", "600123456", "no"])
        self.assertIn("Sin tu permiso", o[-1])
        self.assertEqual(booking.list_bookings(bid), [])

    def test_derivar_y_parar(self):
        bid = self.pelu()
        r = asistente.responder(bid, "quiero hablar con una persona", "simulador", "611111111")
        self.assertEqual(r["estado"], "derivada")
        self.assertTrue(any("necesita a una persona" in n["text"] for n in db.get_full(bid)["notes"]))
        self.assertEqual(asistente.responder(bid, "hola", "simulador", "611111111", r["conv"])["respuestas"], [])  # una persona atiende
        o, _ = self.conv(bid, ["blablabla", "xyzxyz"])
        self.assertIn("persona", o[1])
        # WhatsApp: parado por defecto, nunca contesta
        self.assertEqual(asistente.responder(bid, "hola", "whatsapp", "622222222")["respuestas"], [])

    def test_fechas(self):
        lun = date(2026, 12, 7)  # lunes
        self.assertEqual(asistente.parse_fecha("manana", lun), date(2026, 12, 8))
        self.assertEqual(asistente.parse_fecha("el viernes", lun), date(2026, 12, 11))
        self.assertEqual(asistente.parse_fecha("el lunes", lun), date(2026, 12, 14))
        self.assertEqual(asistente.parse_fecha("pasado manana", lun), date(2026, 12, 9))
        self.assertEqual(asistente.parse_fecha("15/12", lun), date(2026, 12, 15))
        self.assertEqual(asistente.parse_fecha("el 3", lun), date(2027, 1, 3))
        self.assertIsNone(asistente.parse_fecha("31/02", lun))
        self.assertEqual(asistente.parse_hora("a las 11", ["10:00", "11:00"]), "11:00")
        self.assertEqual(asistente.parse_hora("10:30", ["10:00", "10:30"]), "10:30")

    def test_calidad_activar_y_detener(self):
        bid = self.pelu()
        q = asistente.calidad(bid)
        self.assertFalse(q["ok"])  # falta una pregunta frecuente por rellenar
        cfg = asistente.get_config(bid)
        cfg["faqs"][-1]["a"] = "Aceptamos tarjeta y efectivo."
        asistente.save_config(bid, cfg)
        q = asistente.calidad(bid)
        self.assertTrue(q["ok"], q)
        self.assertEqual([b for b in booking.list_bookings(bid) if b["status"] == "confirmada"], [])   # la reserva de prueba se cancela
        self.assertEqual(db.q("SELECT COUNT(*) n FROM conversations WHERE contact='calidad-test'")[0]["n"], 0)
        with self.assertRaises(ValueError):
            asistente.activar(bid)  # canal simulador
        cfg["canal"] = "whatsapp"
        asistente.save_config(bid, cfg)
        with self.assertRaises(ValueError):
            asistente.activar(bid)  # WhatsApp sin configurar
        whatsapp.guardar_config({"token": "T", "app_secret": "S"})
        whatsapp.vincular(bid, "1234567890")
        asistente.activar(bid)
        self.assertTrue(asistente.get_config(bid)["activo"])
        self.assertIn("asistente", asistente.responder(bid, "hola", "whatsapp", "633333333")["respuestas"][0].lower())
        asistente.detener(bid)
        self.assertEqual(asistente.responder(bid, "hola", "whatsapp", "633333333")["respuestas"], [])

    def test_ia_solo_con_datos_del_negocio(self):
        bid = self.pelu()
        llm.set_cfg("automatizaciones", {"provider": "ollama"})
        cfg = asistente.get_config(bid)
        cfg["usar_ia"] = True
        asistente.save_config(bid, cfg)
        llm.http = lambda url, body, headers=None, timeout=120: {"message": {"content": "Hacemos corte, tinte y peinado."}}
        self.assertIn("tinte", asistente.responder(bid, "¿tenéis algo para el pelo rizado?", "simulador", "x", prueba=True)["respuestas"][0])
        llm.http = lambda url, body, headers=None, timeout=120: {"message": {"content": "DERIVAR"}}
        self.assertEqual(asistente.responder(bid, "¿tenéis extensiones de pestañas?", "simulador", "y", prueba=True)["estado"], "derivada")
        llm.http = lambda url, body, headers=None, timeout=120: {"message": {"content": "Las extensiones cuestan 90 euros."}}
        r = asistente.responder(bid, "¿ponéis extensiones de pelo?", "simulador", "z", prueba=True)
        self.assertNotIn("extensiones cuestan", " ".join(r["respuestas"]))  # cifra inventada: descartada


class TestWhatsApp(Base):
    def test_firma_webhook_y_dedupe(self):
        bid = self.pelu()
        cfg = asistente.get_config(bid)
        cfg["canal"] = "whatsapp"
        cfg["faqs"][-1]["a"] = "Tarjeta y efectivo."
        asistente.save_config(bid, cfg)
        whatsapp.guardar_config({"token": "TOK", "app_secret": "SEC"})
        whatsapp.vincular(bid, "555")
        asistente.activar(bid)
        enviados = []
        whatsapp.http = lambda url, body, headers, timeout=15: enviados.append((url, body, headers)) or (200, {})
        payload = {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "555"}, "messages": [{"from": "34600", "id": "wamid.1", "type": "text", "text": {"body": "hola"}}]}}]}]}
        raw = json.dumps(payload).encode()
        firma = "sha256=" + hmac.new(b"SEC", raw, hashlib.sha256).hexdigest()
        self.assertTrue(whatsapp.firma_valida(raw, firma))
        self.assertFalse(whatsapp.firma_valida(raw, "sha256=00"))
        whatsapp.procesar(payload)
        whatsapp.procesar(payload)  # Meta reintenta: no se responde dos veces
        self.assertEqual(len(enviados), 1)
        self.assertEqual((enviados[0][1]["to"], enviados[0][2]["Authorization"]), ("34600", "Bearer TOK"))
        self.assertEqual(whatsapp.verificar_get({"hub.mode": ["subscribe"], "hub.verify_token": [whatsapp.estado()["verify_token"]], "hub.challenge": ["abc"]}), "abc")
        self.assertIsNone(whatsapp.verificar_get({"hub.mode": ["subscribe"], "hub.verify_token": ["mal"], "hub.challenge": ["abc"]}))
        with self.assertRaises(ValueError):
            b2 = self.pelu("Otra", "931999999")
            whatsapp.vincular(b2, "555")

    def test_http_webhook_y_oauth(self):
        srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        whatsapp.guardar_config({"token": "T", "app_secret": "SEC"})
        base = "http://127.0.0.1:%d" % port
        rq = urllib.request.Request(base + "/api/whatsapp/webhook", data=b"{}", method="POST", headers={"X-Hub-Signature-256": "sha256=00", "Host": "tunel.example.com"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(rq)
        self.assertEqual(e.exception.code, 403)
        raw = b'{"entry":[]}'
        ok = urllib.request.Request(base + "/api/whatsapp/webhook", data=raw, method="POST", headers={"X-Hub-Signature-256": "sha256=" + hmac.new(b"SEC", raw, hashlib.sha256).hexdigest(), "Host": "tunel.example.com"})
        self.assertEqual(urllib.request.urlopen(ok).status, 200)
        otra = urllib.request.Request(base + "/api/businesses", headers={"Host": "tunel.example.com"})  # el resto de la API no se expone por el túnel
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(otra)
        self.assertEqual(e.exception.code, 403)
        page = urllib.request.urlopen(base + "/oauth/callback?code=x&state=malo").read().decode()
        self.assertIn("No se pudo conectar", page)
        for p in ("/api/llm", "/api/google", "/api/whatsapp", "/api/censo", "/api/barrios", "/api/connections", "/api/proveedor"):
            self.assertEqual(urllib.request.urlopen(base + p).status, 200, p)
        srv.shutdown()


class TestContratosDiagnostico(Base):
    def test_contrato_docx(self):
        bid = self.pelu()
        contratos.guardar_proveedor({"nombre": "Bieleo Digital", "nif": "12345678Z", "domicilio": "Barcelona", "email": "a@b.es"})
        nombre, datos = contratos.generar(bid, {"precio": "600", "plazo_dias": "15"})
        z = zipfile.ZipFile(io.BytesIO(datos))
        self.assertEqual(sorted(z.namelist()), ["[Content_Types].xml", "_rels/.rels", "word/document.xml"])
        for n in z.namelist():
            xml.dom.minidom.parseString(z.read(n))
        doc = z.read("word/document.xml").decode()
        for t in ("Peluquería Lola", "Bieleo Digital", "600", "ENCARGO DE TRATAMIENTO", "BORRADOR ORIENTATIVO"):
            self.assertIn(t, doc)
        self.assertIn('w:highlight w:val="yellow"', doc)   # campos pendientes (NIF del cliente, mantenimiento...)
        self.assertEqual(contratos.archivos(bid), [nombre])
        self.assertEqual(contratos.leer(bid, nombre), datos)
        with self.assertRaises(LookupError):
            contratos.leer(bid, "../../bieleo.db")

    def test_diagnostico(self):
        bid = self.pelu()
        db.update_business(bid, {"web_url": "ejemplo.es"})
        html_malo = "<html><head><title>x</title></head><body><a href='https://instagram.com/x'>ig</a> © 2018 <img src=wp-content/a.png></body></html>"
        diagnostico.descargar = lambda u: ("http://ejemplo.es/", 200, html_malo)
        r = diagnostico.diagnosticar(bid)
        est = {h["tema"]: h["estado"] for h in r["hallazgos"]}
        self.assertEqual((est["Conexión segura (HTTPS)"], est["Adaptada a móvil"], est["Reservas online"], est["Actualización"]), ("mejora",) * 4)
        self.assertIn("página principal", r["nota"])
        self.assertIn("sin HTTPS", herramientas.preparar_propuesta(bid)["texto"])
        html_bueno = '<meta name="viewport" content="x"><a href="https://booksy.com/x">Reserva online</a><a href="tel:931">t</a> © %d' % date.today().year
        diagnostico.descargar = lambda u: ("https://ejemplo.es/", 200, html_bueno)
        est = {h["tema"]: h["estado"] for h in diagnostico.diagnosticar(bid)["hallazgos"]}
        self.assertEqual((est["Reservas online"], est["Teléfono pulsable"]), ("ok", "ok"))
        def boom(u): raise OSError("x")
        diagnostico.descargar = boom
        r = diagnostico.diagnosticar(bid)
        self.assertFalse(r["ok"])
        self.assertIn("No saco conclusiones", r["error"])


class TestRadar2(Base):
    CSV = ("Id_Local;Nom_Local;Nom_Activitat;Direccio_Unica;Nom_Barri;Nom_Districte;Latitud;Longitud;Desc_Tipus_Situacio\n"
           "1;Pelu Marta;Perruqueries;Carrer Verdi 5;la Vila de Gràcia;Gràcia;41.4000;2.1600;Obert\n"
           "2;;Perruqueries i bellesa;Carrer Torrent 9;la Vila de Gràcia;Gràcia;41.4010;2.1610;Obert\n"
           "3;Bar Pepe;Bars;Carrer Gran 1;la Vila de Gràcia;Gràcia;41.4020;2.1620;Obert\n"
           "4;Pelu Raval;Perruqueries;Carrer Ferlandina 3;el Raval;Ciutat Vella;41.3800;2.1700;Obert\n")

    def importar(self):
        (censo.carpeta() / "2022_CensComercialBCN.csv").write_text(self.CSV, encoding="utf-8")
        cab = censo.cabeceras("2022_CensComercialBCN.csv")
        return censo.importar("2022_CensComercialBCN.csv", cab["detectado"]), cab

    def test_importar_censo_y_buscar(self):
        n, cab = self.importar()
        self.assertEqual(n, 4)
        self.assertEqual({k: cab["detectado"][k] for k in ("nombre", "actividad", "direccion", "barrio", "lat", "lon")},
                         {"nombre": "Nom_Local", "actividad": "Nom_Activitat", "direccion": "Direccio_Unica", "barrio": "Nom_Barri", "lat": "Latitud", "lon": "Longitud"})
        r = censo.buscar("la Vila de Gràcia", "Peluquería")
        self.assertEqual(sorted(x["name"] for x in r), ["Pelu Marta", "Sin nombre · Perruqueries i bellesa"])
        self.assertTrue(all("puede haber cambiado" in x["aviso_dato"] for x in r))
        self.assertEqual([x["name"] for x in censo.buscar("Distrito: Ciutat Vella", "Peluquería")], ["Pelu Raval"])
        self.assertEqual(len(censo.buscar("", "Peluquería")), 3)
        self.assertEqual(censo.estado()["anio"], "2022")

    def test_utm(self):
        lat, lon = censo.utm_a_latlon(430500, 4582500)
        self.assertTrue(41.38 < lat < 41.40 and 2.16 < lon < 2.18)

    def test_fusion_y_resiliencia(self):
        self.importar()
        osm = json.dumps({"elements": [{"type": "node", "id": 1, "lat": 41.4000, "lon": 2.1600, "tags": {"name": "Pelu Marta", "phone": "931111222"}}]})
        nom = json.dumps([{"lat": "41.40", "lon": "2.16", "boundingbox": ["41.39", "41.41", "2.15", "2.17"], "osm_type": "relation", "osm_id": 123, "display_name": "la Vila de Gràcia"}])
        consultas = []
        def fake(url, data=None, timeout=30):
            consultas.append(data)
            return nom if "nominatim" in url else osm
        radar.http = fake
        r = radar.search("la Vila de Gràcia", "Peluquería")
        nombres = sorted(x["name"] for x in r["resultados"])
        self.assertEqual(nombres, ["Pelu Marta", "Sin nombre · Perruqueries i bellesa"])   # Pelu Marta no se duplica
        marta = [x for x in r["resultados"] if x["name"] == "Pelu Marta"][0]
        self.assertEqual((marta["phone"], marta["fuente"]), ("931111222", "OpenStreetMap + Censo BCN"))
        q = urllib.parse.unquote(consultas[-1].decode() if consultas[-1] else "")
        self.assertNotIn("area(3600000123)->.a", q)        # polígono municipal local, no sustitución de Nominatim
        self.assertEqual(r["ambito"]["precision"], "oficial")
        self.assertIn('["name"~"(^|[^[:alnum:]])(pelu', q)   # palabras completas en la búsqueda por nombre
        self.assertIn('[!"shop"]', q)                        # solo si no hay una etiqueta que contradiga el sector
        def caida(url, data=None, timeout=30): raise OSError("sin red")
        radar.http = caida
        db.ex("DELETE FROM http_cache")
        r = radar.search("la Vila de Gràcia", "Peluquería")  # OSM caído: el censo sigue dando resultados
        self.assertEqual((r["fuentes"], len(r["resultados"])), (["Censo BCN"], 2))
        self.assertTrue(any("OpenStreetMap" in a for a in r["avisos"]))
        radar.http = lambda url, data=None, timeout=30: nom if "nominatim" in url else osm

    def test_zona_pequena_se_amplia_y_barrios(self):
        radar.http = lambda url, data=None, timeout=30: json.dumps([{"lat": "41.40", "lon": "2.16", "boundingbox": ["41.4000", "41.4001", "2.1600", "2.1601"], "osm_type": "node", "osm_id": 5}])
        g = radar.geocode("el Raval")
        self.assertIsNone(g["area"])
        self.assertGreater(g["bbox"][2] - g["bbox"][0], 0.01)
        self.assertEqual(sum(len(v) for v in barrios.DISTRITOS.values()), 73)
        self.assertEqual(len(barrios.DISTRITOS), 10)


if __name__ == "__main__":
    unittest.main()
