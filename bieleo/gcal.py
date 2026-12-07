"""Google Calendar real (apagado hasta que lo conectes). Permiso mínimo: calendar.app.created
(la app solo crea y gestiona SUS calendarios secundarios; no puede ver tus otros calendarios).
Un calendario privado por negocio. Cita idempotente: el id del evento se deriva de la solicitud."""
import base64
import hashlib
import hmac
import json
import secrets as pysecrets
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

from . import db, secretos

SCOPE = "https://www.googleapis.com/auth/calendar.app.created"
AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/calendar/v3"
TZ = "Europe/Madrid"
REDIRECT = "http://127.0.0.1:8765/oauth/callback"


class GoogleError(Exception):
    def __init__(self, msg, status=0):
        super().__init__(msg)
        self.status = status


def http(method, url, headers=None, body=None, timeout=20):
    """Devuelve (status, dict|texto). Solo lanza excepción si no hay red. Los tests sustituyen esta función."""
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, raw = r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read().decode("utf-8", "replace")
    try:
        return status, json.loads(raw) if raw else {}
    except ValueError:
        return status, raw


def cliente():
    t = secretos.leer("google_client")
    return json.loads(t) if t else None


def guardar_cliente(texto):
    try:
        d = json.loads(texto)
        c = d.get("installed") or d.get("web") or {}
        cid, sec = c["client_id"], c["client_secret"]
    except (ValueError, KeyError, AttributeError):
        raise ValueError("Ese archivo no es un «client_secret» de Google (tipo Aplicación de escritorio).")
    secretos.guardar("google_client", json.dumps({"client_id": cid, "client_secret": sec}))


def conectar_url():
    c = cliente()
    if not c:
        raise GoogleError("Primero sube el archivo de credenciales de Google.")
    state, verifier = pysecrets.token_urlsafe(24), pysecrets.token_urlsafe(48)
    db.set_setting("gcal_state", state)
    db.set_setting("gcal_verifier", verifier)
    chal = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    q = {"client_id": c["client_id"], "redirect_uri": REDIRECT, "response_type": "code", "scope": SCOPE, "access_type": "offline",
         "prompt": "consent", "state": state, "code_challenge": chal, "code_challenge_method": "S256"}
    return AUTH + "?" + urllib.parse.urlencode(q)


def _token_post(form):
    c = cliente()
    form = dict(form, client_id=c["client_id"], client_secret=c["client_secret"])
    try:
        return http("POST", TOKEN, {"Content-Type": "application/x-www-form-urlencoded"}, urllib.parse.urlencode(form).encode())
    except OSError as e:
        raise ConnectionError("No hay conexión con Google (%s)." % type(e).__name__)


def callback(code, state):
    if not state or not hmac.compare_digest(state, db.get_setting("gcal_state") or "-"):
        raise GoogleError("La respuesta de Google no coincide con la petición (state). Vuelve a pulsar Conectar.")
    st, d = _token_post({"code": code, "grant_type": "authorization_code", "redirect_uri": REDIRECT, "code_verifier": db.get_setting("gcal_verifier")})
    if st != 200 or "refresh_token" not in (d if isinstance(d, dict) else {}):
        raise GoogleError("Google no ha concedido la conexión (%s)." % (d.get("error_description") or d.get("error") if isinstance(d, dict) else st), st)
    secretos.guardar("google_tokens", json.dumps({"refresh_token": d["refresh_token"], "access_token": d["access_token"],
                                                   "expires_at": time.time() + d.get("expires_in", 3600), "obtenido": date.today().isoformat()}))
    db.set_setting("gcal_state", "")
    db.set_setting("gcal_verifier", "")


def _tokens():
    t = secretos.leer("google_tokens")
    return json.loads(t) if t else None


def _access(forzar=False):
    t = _tokens()
    if not t:
        raise GoogleError("Google Calendar no está conectado.")
    if not forzar and t["expires_at"] - 60 > time.time():
        return t["access_token"]
    st, d = _token_post({"refresh_token": t["refresh_token"], "grant_type": "refresh_token"})
    if st != 200:
        raise GoogleError("La conexión con Google ha caducado o se ha revocado. Vuelve a conectar "
                          "(si tu proyecto de Google está en modo «Pruebas», caduca cada 7 días).", st)
    t.update(access_token=d["access_token"], expires_at=time.time() + d.get("expires_in", 3600))
    secretos.guardar("google_tokens", json.dumps(t))
    return t["access_token"]


def api(method, path, params=None, body=None):
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    for intento in (0, 1):
        try:
            st, d = http(method, url, {"Authorization": "Bearer " + _access(intento == 1), "Content-Type": "application/json"},
                         json.dumps(body).encode() if body is not None else None)
        except OSError as e:
            raise ConnectionError("No hay conexión con Google (%s)." % type(e).__name__)
        if st == 401 and intento == 0:
            continue
        if st >= 400:
            msg = d.get("error", {}).get("message", "") if isinstance(d, dict) and isinstance(d.get("error"), dict) else str(d)[:200]
            raise GoogleError("Google respondió %s: %s" % (st, msg), st)
        return d


def estado():
    t = None
    try:
        t = _tokens()
    except Exception:
        pass
    return {"cliente": secretos.existe("google_client"), "conectado": bool(t), "obtenido": (t or {}).get("obtenido", ""),
            "protegido": secretos.modo() == "dpapi", "scope": SCOPE}


def desconectar():
    t = _tokens()
    if t:
        try:
            http("POST", "https://oauth2.googleapis.com/revoke?token=" + urllib.parse.quote(t["refresh_token"]), {"Content-Type": "application/x-www-form-urlencoded"}, b"")
        except OSError:
            pass
    secretos.borrar("google_tokens")


def calendario_negocio(bid):
    return db.get_setting("gcal_cal_%d" % bid)


def crear_calendario(bid):
    nombre = db.q("SELECT name FROM businesses WHERE id=?", (bid,))[0]["name"]
    r = api("POST", "/calendars", body={"summary": "Agente Bieleo – pruebas – %s" % nombre, "timeZone": TZ})
    db.set_setting("gcal_cal_%d" % bid, r["id"])
    return r["id"]


def usar_simulada(bid):
    db.ex("DELETE FROM settings WHERE k=?", ("gcal_cal_%d" % bid,))


def probar(bid):
    cid = calendario_negocio(bid)
    n = len(api("GET", "/calendars/%s/events" % urllib.parse.quote(cid, safe=""), {"maxResults": 5}).get("items", []))
    return "Conexión correcta. Eventos próximos leídos: %d." % n


def _event_id(bid, key):
    return hashlib.sha1(("%d:%s" % (bid, key)).encode()).hexdigest()  # solo 0-9a-f: válido como id de Google


class GoogleCalendar:
    mode = "google"

    def _cal(self, bid):
        return urllib.parse.quote(calendario_negocio(bid), safe="")

    def busy(self, bid, day):
        d = date.fromisoformat(day)
        items = api("GET", "/calendars/%s/events" % self._cal(bid), {
            "timeMin": (d - timedelta(days=1)).isoformat() + "T00:00:00Z", "timeMax": (d + timedelta(days=2)).isoformat() + "T00:00:00Z",
            "singleEvents": "true", "timeZone": TZ, "maxResults": 250}).get("items", [])
        out = []
        for ev in items:
            if ev.get("status") == "cancelled" or ev.get("transparency") == "transparent":
                continue
            s, e = ev["start"], ev["end"]
            a, b = (s["dateTime"][:16], e["dateTime"][:16]) if "dateTime" in s else (s["date"] + "T00:00", e["date"] + "T00:00")
            if a < day + "T23:59" and b > day + "T00:00":
                out.append({"start": a, "end": b})
        return out

    def existe(self, bid, key):
        try:
            ev = api("GET", "/calendars/%s/events/%s" % (self._cal(bid), _event_id(bid, key)))
            return ev.get("status") != "cancelled"
        except GoogleError as e:
            if e.status in (404, 410):
                return False
            raise ConnectionError(str(e))

    def create_event(self, bid, key, summary, start, end):
        from .booking import CalendarBusy
        with db.LOCK:
            if self.existe(bid, key):      # reintento de una solicitud que ya creó el evento
                return _event_id(bid, key)
            for e in self.busy(bid, start[:10]):
                if start < e["end"] and end > e["start"]:
                    raise CalendarBusy()
            eid = _event_id(bid, key)
            body = {"id": eid, "summary": summary, "start": {"dateTime": start + ":00", "timeZone": TZ}, "end": {"dateTime": end + ":00", "timeZone": TZ},
                    "extendedProperties": {"private": {"bieleo_business": str(bid), "bieleo_key": key}}}
            try:
                return api("POST", "/calendars/%s/events" % self._cal(bid), body=body)["id"]
            except GoogleError as e:
                if e.status == 409:   # la misma solicitud ya creó este evento
                    return eid
                raise ConnectionError(str(e))

    def delete_event(self, bid, key):
        try:
            api("DELETE", "/calendars/%s/events/%s" % (self._cal(bid), _event_id(bid, key)))
        except GoogleError as e:
            if e.status not in (404, 410):
                raise


google = GoogleCalendar()
