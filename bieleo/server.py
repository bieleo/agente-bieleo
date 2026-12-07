"""Servidor local (solo 127.0.0.1). API JSON + interfaz web + web generada."""
import json
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import agents, barrios, booking, censo, db, diagnostico, engines, gcal, herramientas, images, learn, llm, radar, rutas2, rutas3, rutas4, rutas5, rutas6, rutas7, rutas_busqueda_exacta, rutas_google_ficha, sitebuilder, whatsapp

ROOT = Path(__file__).resolve().parent.parent
PORT = 8765
ROUTES = []
SETTINGS_KEYS = ("sim_cal_fail", "sim_task_fail")


class Raw:
    def __init__(self, body, ctype, code=200, headers=None):
        self.body, self.ctype, self.code, self.headers = body, ctype, code, headers or {}


def route(method, pattern):
    def deco(f):
        ROUTES.append((method, re.compile("^" + pattern + "$"), f))
        return f
    return deco


def _need(bid):
    if not db.q("SELECT 1 FROM businesses WHERE id=?", (bid,)):
        raise LookupError("Negocio no encontrado.")


@route("GET", "/")
def index(g, qs, b):
    return Raw((ROOT / "web" / "index.html").read_bytes(), "text/html; charset=utf-8")


@route("GET", "/api/agents")
def r_agents(g, qs, b):
    return 200, agents.overview()


@route("GET", "/api/engines")
def r_engines(g, qs, b):
    return 200, engines.check_all()


@route("GET", "/api/settings")
def r_settings(g, qs, b):
    return 200, {k: db.get_setting(k) for k in SETTINGS_KEYS}


@route("POST", "/api/settings")
def r_settings_set(g, qs, b):
    for k in SETTINGS_KEYS:
        if k in b:
            db.set_setting(k, b[k])
    return 200, {}


@route("GET", "/api/businesses")
def r_list(g, qs, b):
    return 200, db.list_businesses()


@route("POST", "/api/businesses")
def r_add(g, qs, b):
    return db.add_business(b, bool(b.get("force")))


@route("GET", r"/api/businesses/(\d+)")
def r_get(g, qs, b):
    r = db.get_full(int(g[0]))
    if r:
        r["bookings"] = booking.list_bookings(int(g[0]))
    return (200, r) if r else (404, {"error": "Negocio no encontrado."})


@route("PUT", r"/api/businesses/(\d+)")
def r_put(g, qs, b):
    _need(int(g[0]))
    return db.update_business(int(g[0]), b)


@route("DELETE", r"/api/businesses/(\d+)")
def r_del(g, qs, b):
    if qs.get("confirm") != ["1"]:
        return 400, {"error": "Falta la confirmación."}
    db.delete_business(int(g[0]))
    return 200, {}


@route("POST", r"/api/businesses/(\d+)/contacts")
def r_contact(g, qs, b):
    _need(int(g[0]))
    db.add_contact(int(g[0]), b)
    return 200, {}


@route("POST", r"/api/businesses/(\d+)/notes")
def r_note(g, qs, b):
    _need(int(g[0]))
    db.add_note(int(g[0]), b)
    return 200, {}


@route("DELETE", r"/api/businesses/(\d+)/(contacts|notes)/(\d+)")
def r_child_del(g, qs, b):
    db.ex("DELETE FROM %s WHERE id=? AND business_id=?" % g[1], (int(g[2]), int(g[0])))
    return 200, {}


@route("POST", r"/api/businesses/(\d+)/web-request")
def r_webreq(g, qs, b):
    _need(int(g[0]))
    return 200, {"run_id": agents.request_web(int(g[0]))}


@route("GET", r"/api/businesses/(\d+)/runs")
def r_runs(g, qs, b):
    return 200, agents.runs(int(g[0]))


@route("POST", r"/api/runs/(\w+)/resume")
def r_resume(g, qs, b):
    agents.resume(g[0])
    return 200, {}


@route("GET", r"/api/businesses/(\d+)/site")
def r_site(g, qs, b):
    bid = int(g[0])
    return 200, {"site": sitebuilder.get_site(bid), "versions": sitebuilder.versions(bid), "bookings": booking.list_bookings(bid)}


@route("PATCH", r"/api/businesses/(\d+)/site")
def r_site_edit(g, qs, b):
    return 200, {"version": sitebuilder.edit(int(g[0]), b.get("changes") or {})}


@route("POST", r"/api/businesses/(\d+)/site/restore")
def r_restore(g, qs, b):
    return 200, {"version": sitebuilder.restore(int(g[0]), b.get("version"))}


@route("POST", r"/api/businesses/(\d+)/photo")
def r_photo(g, qs, b):
    bid = int(g[0])
    _need(bid)
    rel = images.save_photo(bid, b.get("filename", ""), b.get("data", ""))
    ver = sitebuilder.replace_image(bid, b["target"], rel) if b.get("target") else None
    return 200, {"file": rel, "version": ver}


@route("GET", r"/api/businesses/(\d+)/export")
def r_export(g, qs, b):
    if not sitebuilder.get_site(int(g[0])):
        return 404, {"error": "Aún no hay web."}
    final = qs.get("final") == ["1"]
    contenido = sitebuilder.export_zip(int(g[0]), final=final)
    return Raw(contenido, "application/zip", headers={"Content-Disposition": "attachment; filename=%s-%s.zip" % ("web-final" if final else "borrador-web", g[0])})


@route("GET", "/api/radar/options")
def r_radar_opt(g, qs, b):
    return 200, list(radar.ACTIVIDADES)


@route("GET", "/api/barrios")
def r_barrios(g, qs, b):
    return 200, barrios.opciones()


@route("GET", "/api/censo")
def r_censo(g, qs, b):
    return 200, censo.estado()


@route("GET", "/api/censo/cabeceras")
def r_censo_cab(g, qs, b):
    return 200, censo.cabeceras((qs.get("archivo") or [""])[0])


@route("POST", "/api/censo/importar")
def r_censo_imp(g, qs, b):
    return 200, {"filas": censo.importar(b.get("archivo", ""), b.get("mapa") or {})}


@route("POST", r"/api/businesses/(\d+)/diagnostico")
def r_diag(g, qs, b):
    _need(int(g[0]))
    return 200, diagnostico.diagnosticar(int(g[0]))


@route("POST", "/api/radar/search")
def r_radar(g, qs, b):
    try:
        pagina = b.get("pagina")
        if pagina is None:
            pagina = 1
        por_pagina = b.get("por_pagina", 100)
        filtros = b.get("filtros")
        if "busqueda_id" in b:
            return 200, radar.pagina_radar(b["busqueda_id"], pagina, por_pagina, filtros=filtros)
        seleccionadas = b.get("fuentes", ("osm", "censo"))
        if not isinstance(seleccionadas, (list, tuple)) or not all(isinstance(s, str) for s in seleccionadas):
            return 400, {"error": "Selecciona las fuentes del radar."}
        if not seleccionadas:
            return 400, {"error": "Selecciona al menos una fuente antes de buscar."}
        return 200, radar.search(b.get("zona"), b.get("actividad"), tuple(seleccionadas),
                                 b.get("municipio") or "Barcelona", centro=b.get("centro"),
                                 pagina=pagina, por_pagina=por_pagina, filtros=filtros)
    except radar.RadarError as e:
        return 502, {"error": str(e)}
    except ValueError as e:
        return 400, {"error": str(e)}


@route("POST", "/api/radar/add")
def r_radar_add(g, qs, b):
    from datetime import date
    it = b.get("item") or {}
    ref = str(it.get("osm_ref") or "")
    if ref.startswith("fsq/") and db.get_setting("fsq_guardar") != "1":
        # Foursquare (plan de pago por uso) no permite guardar sus datos: solo el identificador y lo que escribas tú
        m = b.get("manual") or {}
        if not str(m.get("name", "")).strip():
            return 400, {"error": "Foursquare no permite guardar sus datos en tu plan: escribe tú el nombre (y lo que quieras guardar).", "requiere_manual": True}
        hoy = date.today().isoformat()
        d = {k: str(m.get(k) or "") for k in ("name", "phone", "address", "email", "web_url", "neighborhood")}
        d.update(osm_ref=ref, source="Encontrado con Foursquare (%s, %s); datos escritos por ti" % (ref, hoy), activity=b.get("actividad") or "",
                 sources={"name": {"fuente": "Escrito por ti", "url": "", "fecha": hoy}})
        return db.add_business(d, bool(b.get("force")))
    d = {k: it.get(k) for k in ("name", "phone", "email", "address", "web_url", "web_status", "neighborhood", "source", "osm_ref", "lat", "lon", "sources")}
    d["activity"] = b.get("actividad") or ""
    return db.add_business(d, bool(b.get("force")))


@route("POST", r"/api/businesses/(\d+)/web-check")
def r_webcheck(g, qs, b):
    _need(int(g[0]))
    return 200, radar.check_web(int(g[0]))


@route("POST", r"/api/businesses/(\d+)/propuesta")
def r_propuesta(g, qs, b):
    _need(int(g[0]))
    return 200, herramientas.preparar_propuesta(int(g[0]))


@route("GET", r"/api/businesses/(\d+)/legal")
def r_legal(g, qs, b):
    _need(int(g[0]))
    return 200, herramientas.revisar_contacto(int(g[0]))


@route("POST", r"/api/businesses/(\d+)/bookings/(\d+)/cancel")
def r_cancel(g, qs, b):
    booking.cancel(int(g[0]), int(g[1]))
    return 200, {}


@route("POST", r"/api/notes/(\d+)/done")
def r_done(g, qs, b):
    db.ex("UPDATE notes SET done = 1 - done WHERE id=?", (int(g[0]),))
    return 200, {}


@route("GET", "/api/analytics")
def r_analytics(g, qs, b):
    return 200, herramientas.resumen()


@route("GET", "/api/connections")
def r_conn(g, qs, b):
    return 200, herramientas.conexiones()


@route("GET", "/api/learnings")
def r_learn(g, qs, b):
    return 200, learn.listing()


@route("POST", r"/api/learnings/(\d+)")
def r_learn_decide(g, qs, b):
    learn.decide(int(g[0]), b.get("decision"), bool(b.get("promote")))
    return 200, {}


@route("GET", "/api/backup")
def r_backup(g, qs, b):
    return Raw(herramientas.copia_seguridad(), "application/zip", headers={"Content-Disposition": "attachment; filename=copia-bieleo.zip"})


@route("GET", r"/site/(\d+)")
def r_page(g, qs, b):
    page = sitebuilder.render_served(int(g[0]))
    return Raw(page.encode(), "text/html; charset=utf-8") if page else (404, {"error": "Aún no hay web."})


@route("GET", r"/media/(\d+)/(.+)")
def r_media(g, qs, b):
    base = (db.DATA / "media" / g[0]).resolve()
    p = (base / g[1]).resolve()
    if base not in p.parents or not p.is_file():
        return 404, {"error": "No existe."}
    ct = {".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp"}.get(p.suffix.lower(), "image/jpeg")
    return Raw(p.read_bytes(), ct)


@route("GET", r"/api/public/(\d+)/slots")
def r_slots(g, qs, b):
    return 200, {"slots": booking.slots(int(g[0]), (qs.get("date") or [""])[0], (qs.get("service") or [""])[0])}


@route("POST", r"/api/public/(\d+)/book")
def r_book(g, qs, b):
    return booking.book(int(g[0]), b)


rutas2.registrar(route, Raw, _need)
rutas3.registrar(route, Raw, _need)
rutas4.registrar(route, Raw, _need)
rutas5.registrar(route, Raw, _need)
rutas6.registrar(route, Raw, _need)
rutas7.registrar(route, Raw, _need)
rutas_google_ficha.registrar(route, Raw, _need)
rutas_busqueda_exacta.registrar(route, Raw, _need)

@route("GET", r"/api/businesses/(\d+)/afectados")
def r_afectados(g, qs, b):
    from . import impacto
    return 200, impacto.vista(int(g[0]))


@route("POST", r"/api/businesses/(\d+)/afectados")
def r_aplica_afectados(g, qs, b):
    from . import impacto
    return 200, impacto.aplicar(int(g[0]), b)



class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _allowed(self, public):
        if self.path.split("?")[0] == "/api/whatsapp/webhook":
            return True   # llega por un túnel público: se protege con la firma de Meta
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            return False
        o = self.headers.get("Origin")
        return public or not o or urlparse(o).hostname in ("127.0.0.1", "localhost")

    def _send(self, code, body, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(204, b"", "text/plain", {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "Content-Type"})

    def _handle(self, method):
        u = urlparse(self.path)
        public = u.path.startswith("/api/public/")
        cors = {"Access-Control-Allow-Origin": "*"} if public else {}
        if not self._allowed(public):
            return self._send(403, b'{"error":"Acceso no permitido"}', "application/json")
        if u.path.startswith("/api/privado/"):
            # Solo el panel del navegador local; no usar por túnel, webhook ni desde otra página.
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            same_site = self.headers.get("Sec-Fetch-Site") == "same-origin"
            if not (same_site and (method == "GET" or origin == "http://" + host)):
                return self._send(403, b'{"error":"Abre Conexiones desde el navegador local de la aplicacion."}', "application/json")
            cors["Cache-Control"] = "no-store"
        body = {}
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        if u.path == "/api/whatsapp/webhook":
            if method == "GET":
                ch = whatsapp.verificar_get(parse_qs(u.query))
                return self._send(200 if ch else 403, (ch or "forbidden").encode(), "text/plain")
            if method == "POST":
                if not whatsapp.firma_valida(raw, self.headers.get("X-Hub-Signature-256")):
                    return self._send(403, b"firma no valida", "text/plain")
                try:
                    threading.Thread(target=whatsapp.procesar, args=(json.loads(raw),), daemon=True).start()
                except ValueError:
                    return self._send(400, b"json no valido", "text/plain")
                return self._send(200, b"ok", "text/plain")
        if raw:
            try:
                body = json.loads(raw)
            except ValueError:
                return self._send(400, b'{"error":"JSON no valido"}', "application/json", cors)
        for m, rx, f in ROUTES:
            mt = rx.match(u.path)
            if m == method and mt:
                try:
                    r = f(mt.groups(), parse_qs(u.query), body)
                except LookupError as e:
                    r = (404, {"error": str(e)})
                except (ValueError, gcal.GoogleError, llm.LLMError) as e:
                    r = (400, {"error": str(e)})
                except (KeyError, IndexError, TypeError) as e:
                    r = (400, {"error": "Dato no válido: %s" % e})
                except Exception as e:
                    r = (500, {"error": str(e)})
                if isinstance(r, Raw):
                    return self._send(r.code, r.body, r.ctype, r.headers)
                return self._send(r[0], json.dumps(r[1], ensure_ascii=False).encode(), "application/json; charset=utf-8", cors)
        self._send(404, b'{"error":"No existe"}', "application/json")

    def do_GET(self): self._handle("GET")
    def do_POST(self): self._handle("POST")
    def do_PUT(self): self._handle("PUT")
    def do_PATCH(self): self._handle("PATCH")
    def do_DELETE(self): self._handle("DELETE")


def serve(open_browser=True, port=PORT):
    db.init()
    gcal.REDIRECT = "http://127.0.0.1:%d/oauth/callback" % port
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    print("Agente Bieleo en http://127.0.0.1:%d  (Ctrl+C para parar)" % port)
    if open_browser:
        webbrowser.open("http://127.0.0.1:%d" % port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return srv
