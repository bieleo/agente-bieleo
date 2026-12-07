import json, tempfile, threading, unittest, urllib.request, xml.dom.minidom
from pathlib import Path
from bieleo import agents, chat, db, fuentes, images, llm, publicidad, radar, secretos, server, sitebuilder, video
from tests.test_flow import wait


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DATA = Path(self.tmp.name)
        db.init()
        agents.PACE = 0

    def tearDown(self):
        self.tmp.cleanup()

    def pelu(self, name="Pelu Marta", phone="931234567"):
        bid = db.add_business({"name": name, "activity": "Peluquería", "neighborhood": "Gràcia", "phone": phone, "address": "Carrer Verdi 5"}, True)[1]["id"]
        agents.request_web(bid)
        wait(bid)
        return bid


class TestChat(Base):
    def test_coordinador_ejecuta_ordenes(self):
        bid = db.add_business({"name": "Pelu Marta", "activity": "Peluquería", "phone": "931234567"}, True)[1]["id"]
        r = chat.hablar("coordinador", "Crea la web de Pelu Marta")
        self.assertIn("Encargo en marcha", r["respuesta"])
        self.assertEqual(r["enlaces"][0]["id"], bid)
        wait(bid)
        self.assertIsNotNone(sitebuilder.get_site(bid))
        r = chat.hablar("coordinador", "haz un cartel para stories de marta")
        cid = r["enlaces"][0]["creatividad"]
        self.assertEqual(publicidad.get(cid)["data"]["formato"], "story")
        r = chat.hablar("coordinador", "Haz un vídeo de Pelu Marta")
        self.assertEqual(video.get(r["enlaces"][0]["creatividad"])["tipo"], "video")
        r = chat.hablar("coordinador", "Haz el contrato de Pelu Marta, precio 600 y mantenimiento 30")
        self.assertTrue(r["enlaces"][0]["url"].endswith(".docx"))
        self.assertIn("amarillo", r["respuesta"])
        self.assertIn("Negocios: 1", chat.hablar("coordinador", "dame un resumen")["respuesta"])
        self.assertIn("Pelu Marta", chat.hablar("coordinador", "¿qué negocios tengo?")["respuesta"])
        self.assertIn("BORRADOR", chat.hablar("coordinador", "prepara la propuesta para Pelu Marta")["respuesta"])
        self.assertIn("Puedes pedirme", chat.hablar("coordinador", "ayuda")["respuesta"])
        self.assertEqual(chat.hablar("coordinador", "abre el radar")["enlaces"][0]["vista"], "radar")
        self.assertGreaterEqual(len(chat.historial("coordinador")), 18)

    def test_aclara_negocio_y_pide_datos_que_faltan(self):
        self.pelu("Pelu Marta", "931111111")
        self.pelu("Pelu Marga", "931222222")
        r = chat.hablar("coordinador", "prepara la propuesta para pelu")
        self.assertTrue(r["opciones"])
        self.assertIn("(Pelu Marta)", r["opciones"][0]["enviar"] + r["opciones"][1]["enviar"])
        self.assertIn("¿En qué barrio?", chat.hablar("coordinador", "busca peluquerías")["respuesta"])
        self.assertIn("¿Qué actividad", chat.hablar("coordinador", "busca negocios en Gràcia")["respuesta"])
        bid = self.pelu("Bar Pepe", "931333333")
        self.assertIn("Estado del último encargo de Bar Pepe", chat.hablar("coordinador", "¿cómo va este negocio?", bid)["respuesta"])  # usa la ficha abierta

    def test_buscar_desde_el_chat(self):
        nom = json.dumps([{"lat": "41.40", "lon": "2.16", "boundingbox": ["41.39", "41.41", "2.15", "2.17"], "osm_type": "relation", "osm_id": 1}])
        ovp = json.dumps({"elements": [{"type": "node", "id": 1, "lat": 41.4, "lon": 2.16, "tags": {"name": "Pelu X", "phone": "931"}}]})
        radar.http = lambda url, data=None, timeout=30: nom if "nominatim" in url else ovp
        r = chat.hablar("coordinador", "Busca peluquerías en la Vila de Gràcia")
        self.assertIn("Pelu X", r["respuesta"])
        self.assertEqual((r["enlaces"][0]["vista"], r["enlaces"][0]["act"]), ("radar", "Peluquería"))
        self.assertEqual(db.q("SELECT COUNT(*) n FROM businesses")[0]["n"], 0)    # no guarda nada sin tu decisión
        def caida(url, data=None, timeout=30): raise OSError("x")
        radar.http = caida
        db.ex("DELETE FROM http_cache")
        self.assertIn("No he podido buscar", chat.hablar("coordinador", "Busca peluquerías en Sants")["respuesta"])

    def test_cada_agente_solo_hace_lo_suyo(self):
        self.pelu()
        r = chat.hablar("comercial", "haz un cartel de Pelu Marta")
        self.assertIn("Eso lo hace Publicidad", r["respuesta"])
        self.assertEqual({e["vista"] for e in r["enlaces"]}, {"agente"})
        self.assertIn("Cartel creado", chat.hablar("publicidad", "haz un cartel de Pelu Marta")["respuesta"])
        self.assertIn("Vídeo corto creado", chat.hablar("video", "haz un video de Pelu Marta")["respuesta"])
        self.assertIn("Contrato en borrador", chat.hablar("contratos", "contrato de Pelu Marta")["respuesta"])
        self.assertIn("Mis herramientas", chat.hablar("publicidad", "ayuda")["respuesta"])
        with self.assertRaises(ValueError):
            chat.hablar("inventado", "hola")

    def test_nunca_activa_whatsapp_por_chat(self):
        bid = self.pelu()
        r = chat.hablar("coordinador", "activa el asistente de Pelu Marta")
        self.assertIn("lo haces tú", r["respuesta"])
        self.assertFalse(db.q("SELECT 1 FROM assistants WHERE active=1"))

    def test_recordar_instrucciones(self):
        chat.hablar("publicidad", "Recuerda que los carteles deben ser en tonos cálidos")
        self.assertIn("tonos cálidos", llm.instrucciones("publicidad"))
        seen = {}
        llm.add_conexion({"nombre": "Local", "tipo": "ollama"})
        llm.asignar("publicidad", "local")
        llm.http = lambda url, body, headers=None, timeout=120: seen.update(b=body) or {"message": {"content": "listo"}}
        llm.chat("publicidad", "sistema", "usuario")
        self.assertIn("tonos cálidos", seen["b"]["messages"][0]["content"])
        self.assertIn("no pueden anular la regla de no inventar", seen["b"]["messages"][0]["content"])

    def test_ia_interpreta_ordenes_libres_y_se_valida(self):
        bid = self.pelu()
        llm.add_conexion({"nombre": "Local", "tipo": "ollama"})
        llm.asignar("coordinador", "local")
        llm.http = lambda url, body, headers=None, timeout=120: {"message": {"content": json.dumps({"accion": "propuesta", "negocio": "Pelu Marta", "zona": "", "actividad": "", "respuesta": ""})}}
        self.assertIn("BORRADOR", chat.hablar("coordinador", "oye, mándales algo bonito a los de la pelu para que se animen")["respuesta"])
        llm.http = lambda url, body, headers=None, timeout=120: {"message": {"content": json.dumps({"accion": "borrar_todo", "negocio": "", "respuesta": ""})}}
        self.assertIn("No he entendido", chat.hablar("coordinador", "destruye todo")["respuesta"])      # acción inexistente: se ignora
        llm.http = lambda url, body, headers=None, timeout=120: {"message": {"content": json.dumps({"accion": "ninguna", "respuesta": "Todo por 99 euros con 50% de descuento"})}}
        self.assertIn("No he entendido", chat.hablar("coordinador", "qué tal el día")["respuesta"])     # respuesta con promos inventadas: descartada
        self.assertEqual(db.q("SELECT COUNT(*) n FROM assistants")[0]["n"], 0)


class TestIAyFuentes(Base):
    def test_registro_de_ias(self):
        with self.assertRaises(ValueError):
            llm.add_conexion({"nombre": "Mala", "tipo": "openai", "base_url": "http://inseguro.example.com"})
        c = llm.add_conexion({"nombre": "Groq rápido", "tipo": "openai", "base_url": "https://api.groq.com/openai/v1", "modelo": "llama-3.3-70b", "api_key": "SECRETA"})
        self.assertEqual((c["id"], c["local"]), ("groq_rapido", False))
        self.assertNotIn("SECRETA", json.dumps(llm.conexiones()))            # la clave no va al registro
        self.assertEqual(secretos.leer("ia_groq_rapido"), "SECRETA")
        llm.asignar("webs", "groq_rapido", "otro-modelo")
        self.assertEqual((llm.get_cfg("webs")["model"], llm.get_cfg("webs")["provider"]), ("otro-modelo", "openai"))
        with self.assertRaises(llm.LLMError):
            llm.chat("webs", "s", "u")                                       # nube sin permiso
        db.set_setting("allow_cloud", "1")
        seen = {}
        llm.http = lambda url, body, headers=None, timeout=120: seen.update(h=headers, u=url) or {"choices": [{"message": {"content": "ok"}}]}
        with self.assertRaises(llm.LLMError):
            llm.chat("webs", "s", "u")
        self.assertFalse(seen)
        self.assertFalse(llm.disponible("webs"))
        llm.del_conexion("groq_rapido")
        self.assertFalse(llm.disponible("webs"))                              # al borrar la IA, el agente queda sin IA
        self.assertIsNone(secretos.leer("ia_groq_rapido"))
        with self.assertRaises(ValueError):
            llm.asignar("webs", "no_existe")

    def test_fuente_pegada_y_fusion(self):
        fid = fuentes.crear_pegar("Mi lista", "Pelu Marta; Carrer Verdi 5; 931111222; https://marta.example; Gràcia; peluquería\nBar Pepe; Carrer Gran 1; ; ; Gràcia; bar\nPelu Raval; Carrer X 2; 932; ; el Raval; peluquería")
        r = fuentes.buscar(fid, "la Vila de Gràcia", "Peluquería")
        self.assertEqual([x["name"] for x in r], ["Pelu Marta"])
        self.assertEqual((r[0]["fuente"], r[0]["web_status"], r[0]["sources"]["phone"]["fuente"]), ("Mi lista", "encontrada", "Mi lista"))
        nom = json.dumps([{"lat": "41.40", "lon": "2.16", "boundingbox": ["41.39", "41.41", "2.15", "2.17"], "osm_type": "relation", "osm_id": 1}])
        ovp = json.dumps({"elements": [{"type": "node", "id": 1, "lat": 41.4, "lon": 2.16, "tags": {"name": "Pelu Marta"}}]})
        radar.http = lambda url, data=None, timeout=30: nom if "nominatim" in url else ovp
        for f in db.q("SELECT id FROM fuente_filas"):
            pass
        db.ex("UPDATE fuente_filas SET lat=41.4001, lon=2.1601 WHERE nombre='Pelu Marta'")
        res = radar.search("la Vila de Gràcia", "Peluquería", ("osm", "f:%d" % fid))
        self.assertEqual(len(res["resultados"]), 1)                           # el mismo negocio en dos fuentes no se duplica
        m = res["resultados"][0]
        self.assertEqual((m["phone"], m["web_status"], m["fuente"]), ("931111222", "encontrada", "OpenStreetMap + Mi lista"))   # y se enriquece
        with self.assertRaises(ValueError):
            fuentes.crear_pegar("x", "   ")
        fuentes.borrar(fid)
        self.assertEqual(db.q("SELECT COUNT(*) n FROM fuente_filas")[0]["n"], 0)

    def test_fuente_csv(self):
        (fuentes.carpeta() / "mis.csv").write_text("Empresa;Categoría;Dirección;Barrio;Teléfono;Web;Latitud;Longitud\nPelu Lola;Peluquería;Carrer A 1;Gràcia;931;lola.example;41.4;2.16\nBar X;Bar;Carrer B;Gràcia;;;;\n", encoding="utf-8")
        info = fuentes.cabeceras_csv("mis.csv")
        self.assertEqual({k: info["detectado"][k] for k in ("nombre", "actividad", "telefono", "web", "lat")}, {"nombre": "Empresa", "actividad": "Categoría", "telefono": "Teléfono", "web": "Web", "lat": "Latitud"})
        fid = fuentes.crear_csv("Mi CSV", "mis.csv", info["detectado"])
        r = fuentes.buscar(fid, "", "Peluquería")
        self.assertEqual([(x["name"], x["phone"], x["lat"]) for x in r], [("Pelu Lola", "931", 41.4)])
        with self.assertRaises(ValueError):
            fuentes.cabeceras_csv("../bieleo.db")

    def test_fuente_api_json(self):
        with self.assertRaises(ValueError):
            fuentes.crear_json("x", {"url": "http://no-https.example", "ruta_lista": "r", "campos": {"nombre": "n"}})
        fid = fuentes.crear_json("Mi API", {"url": "https://api.example.com/lugares?q={q}", "ruta_lista": "data.items", "cabecera": "X-Key", "clave": "K1",
                                            "campos": {"nombre": "title", "direccion": "addr.street", "telefono": "tel", "lat": "pos.0", "lon": "pos.1"}})
        vistos = {}
        def fake(url, headers=None, timeout=20):
            vistos.update(url=url, h=headers)
            return {"data": {"items": [{"title": "Pelu API", "addr": {"street": "Carrer Z"}, "tel": "931", "pos": [41.4, 2.16]}, {"title": ""}]}}
        fuentes.http_json = fake
        r = fuentes.buscar(fid, "Gràcia", "Peluquería")
        self.assertEqual([(x["name"], x["address"], x["lat"]) for x in r], [("Pelu API", "Carrer Z", 41.4)])
        self.assertIn("Peluquer%C3%ADa", vistos["url"])
        self.assertEqual(vistos["h"], {"X-Key": "K1"})
        self.assertEqual(r[0]["sources"]["name"]["fuente"], "Mi API")
        def boom(url, headers=None, timeout=20): raise OSError("x")
        fuentes.http_json = boom
        with self.assertRaises(radar.RadarError):
            fuentes.buscar(fid, "Gràcia", "Peluquería")
        fuentes.http_json = lambda url, headers=None, timeout=20: {"otra": 1}
        with self.assertRaises(radar.RadarError):
            fuentes.buscar(fid, "Gràcia", "Peluquería")
        nom = json.dumps([{"lat": "41.40", "lon": "2.16", "boundingbox": ["41.39", "41.41", "2.15", "2.17"], "osm_type": "relation", "osm_id": 1}])
        radar.http = lambda url, data=None, timeout=30: (_ for _ in ()).throw(OSError("x"))
        fuentes.http_json = boom
        r = radar.search("Gràcia", "Peluquería", ("osm", "f:%d" % fid))      # todo cae: se explica, no se inventa nada
        self.assertEqual(r["resultados"], [])
        self.assertTrue(any("no respondió" in a for a in r["avisos"]))


class TestPubVideo(Base):
    def test_carteles_todos_los_formatos(self):
        bid = self.pelu()
        for f, (_, w, h) in publicidad.FORMATOS.items():
            cid = publicidad.crear(bid, f)
            svg = publicidad.render_id(cid)
            doc = xml.dom.minidom.parseString(svg).documentElement
            self.assertEqual((doc.getAttribute("width"), doc.getAttribute("height")), (str(w), str(h)))
            self.assertIn("Imagen ilustrativa", svg)                       # la imagen generada se marca como ilustrativa
            self.assertIn("Pelu Marta", svg)
        d = publicidad.actualizar(cid, {"titular": "Corte hombre desde 15 € <b>&", "marca": {"color": "#112233"}, "estilo": "color"})
        svg = publicidad.render_id(cid)
        xml.dom.minidom.parseString(svg)
        self.assertIn("&lt;b&gt;&amp;", svg)                               # el texto del usuario va escapado
        self.assertNotIn("Imagen ilustrativa", svg)
        self.assertIn("#112233", svg)
        for malo in ({"marca": {"color": "rojo"}}, {"formato": "cine"}, {"imagen": "../../bieleo.db"}):
            with self.assertRaises(ValueError):
                publicidad.actualizar(cid, malo)

    def test_foto_real_no_lleva_etiqueta_ilustrativa(self):
        import base64
        bid = self.pelu()
        png = base64.b64encode(bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63fcffff3f0300050001ff6d8a3a0c0000000049454e44ae426082")).decode()
        rel = images.save_photo(bid, "foto.png", png)
        cid = publicidad.crear(bid, "story")
        publicidad.actualizar(cid, {"imagen": rel})
        svg = publicidad.render_id(cid)
        self.assertIn("data:image/png;base64", svg)
        self.assertNotIn("Imagen ilustrativa", svg)

    def test_texto_largo_cabe_en_formato_horizontal(self):
        bid = self.pelu()
        cid = publicidad.crear(bid, "facebook")
        publicidad.actualizar(cid, {"titular": "Corte hombre desde 15 € en Gràcia: reserva online sin esperas ni llamadas", "estilo": "color"})
        svg = publicidad.render_id(cid)
        ys = [float(v) for v in __import__("re").findall(r'<text x="\d+" y="(-?[\d.]+)"', svg)]
        self.assertTrue(min(ys) > 0)                                       # nada sale por arriba del lienzo

    def test_sugerencias_con_ia_validadas(self):
        bid = self.pelu()
        base = publicidad.sugerir(bid)
        self.assertFalse(base["ia"])
        self.assertFalse(any("€" in x or "Reserva online" in x for x in base["titulares"] + base["subtitulos"]))
        sitebuilder.edit(bid, {"services.1.name": "Corte hombre confirmado", "services.1.price": 15})
        base = publicidad.sugerir(bid)
        self.assertIn("Corte hombre confirmado · 15 €", base["titulares"])
        llm.add_conexion({"nombre": "Local", "tipo": "ollama"})
        llm.asignar("publicidad", "local")
        buenas = {"titulares": ["Tu peluquería en Gràcia", "Corte hombre confirmado por 15 €"], "subtitulos": ["Información del negocio"]}
        llm.http = lambda url, body, headers=None, timeout=120: {"message": {"content": json.dumps(buenas)}}
        s = publicidad.sugerir(bid)
        self.assertTrue(s["ia"] and s["titulares"][0] == "Tu peluquería en Gràcia")
        malas = {"titulares": ["Primer mes gratis", "2x1 en tintes", "El mejor corte"], "subtitulos": ["50% de descuento"]}
        llm.http = lambda url, body, headers=None, timeout=120: {"message": {"content": json.dumps(malas)}}
        s = publicidad.sugerir(bid)
        self.assertFalse(s["ia"])                                          # ofertas inventadas: se descartan
        self.assertNotIn("Primer mes gratis", s["titulares"])

    def test_video_escenas(self):
        bid = self.pelu()
        vid = video.crear(bid)
        i = video.info(vid)
        self.assertEqual((len(i["escenas"]), i["ancho"], i["alto"], i["total"]), (5, 1080, 1920, 17.0))
        self.assertEqual(i["escenas"][0]["url"], "/api/creatividades/%d/escena/0.svg" % vid)
        for n in range(5):
            xml.dom.minidom.parseString(video.escena_svg(vid, n))
        self.assertIn("Reserva tu cita", video.escena_svg(vid, 4))          # el botón solo en la escena final
        self.assertNotIn("Reserva tu cita</text>", video.escena_svg(vid, 1))
        p = video.get(vid)["data"]
        p["escenas"][1]["duracion"] = 5
        video.actualizar(vid, {"escenas": p["escenas"], "formato": "instagram_post", "marca": {"color": "#222222"}})
        self.assertEqual(video.info(vid)["total"], 18.0)
        self.assertEqual(video.info(vid)["ancho"], 1080)
        for malo in ({"escenas": []}, {"formato": "facebook2"}, {"escenas": [dict(p["escenas"][0], duracion=60)]}, {"escenas": [dict(p["escenas"][0], efecto="explosion")]}):
            with self.assertRaises(ValueError):
                video.actualizar(vid, malo)
        with self.assertRaises(LookupError):
            video.get(publicidad.crear(bid, "story"))                      # un cartel no es un vídeo

    def test_http(self):
        bid = self.pelu()
        srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % port
        def call(m, p, b=None):
            rq = urllib.request.Request(base + p, method=m, data=json.dumps(b).encode() if b is not None else None, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(rq) as r:
                return r.status, r.read(), r.headers.get("Content-Type")
        st, body, _ = call("POST", "/api/chat/coordinador", {"texto": "haz un cartel de Pelu Marta", "bid": bid})
        cid = json.loads(body)["enlaces"][0]["creatividad"]
        st, svg, ct = call("GET", "/api/creatividades/%d/svg" % cid)
        self.assertEqual((st, ct), (200, "image/svg+xml"))
        xml.dom.minidom.parseString(svg)
        st, body, _ = call("POST", "/api/businesses/%d/creatividades" % bid, {"tipo": "video"})
        vid = json.loads(body)["id"]
        self.assertEqual(call("GET", "/api/creatividades/%d/escena/2.svg" % vid)[2], "image/svg+xml")
        d = json.loads(call("GET", "/api/creatividades/%d" % vid)[1])
        self.assertEqual((d["tipo"], len(d["info"]["escenas"])), ("video", 5))
        self.assertEqual(json.loads(call("PATCH", "/api/creatividades/%d" % cid, {"cambios": {"titular": "Hola"}})[1])["titular"], "Hola")
        for p in ("/api/agente/coordinador", "/api/agente/video", "/api/ia", "/api/fuentes", "/api/chat/coordinador"):
            self.assertEqual(call("GET", p)[0], 200, p)
        agente = json.loads(call("GET", "/api/agente/publicidad")[1])
        self.assertTrue(agente["tools"] and agente["active"])               # Publicidad ya tiene herramientas y está activa
        self.assertTrue(json.loads(call("GET", "/api/agente/video")[1])["active"])
        srv.shutdown()


if __name__ == "__main__":
    unittest.main()
