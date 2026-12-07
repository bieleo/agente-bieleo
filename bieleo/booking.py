"""Reservas. Agenda SIMULADA (SQLite local) con la misma interfaz que tendrá el adaptador de Google Calendar.
Reglas: sin solapes, solicitud repetida = misma cita, confirmar solo si el evento se guardó en la agenda."""
from datetime import date, datetime, timedelta

from . import db, sitebuilder

STEP = 30
FMT = "%Y-%m-%dT%H:%M"


class CalendarBusy(Exception):
    pass


class SimulatedCalendar:
    mode = "simulada"

    def busy(self, bid, day):
        return db.q('SELECT start,"end" FROM cal_events WHERE business_id=? AND start LIKE ?', (bid, day + "%"))

    def existe(self, bid, key):
        return bool(db.q("SELECT 1 FROM cal_events WHERE business_id=? AND ev_key=?", (bid, key)))

    def delete_event(self, bid, key):
        db.ex("DELETE FROM cal_events WHERE business_id=? AND ev_key=?", (bid, key))

    def create_event(self, bid, key, summary, start, end):
        with db.LOCK:
            if db.get_setting("sim_cal_fail") == "1":
                raise ConnectionError("La agenda no responde (fallo simulado)")
            old = db.q("SELECT id FROM cal_events WHERE business_id=? AND ev_key=?", (bid, key))
            if old:
                return "sim-%d" % old[0]["id"]
            for e in self.busy(bid, start[:10]):
                if start < e["end"] and end > e["start"]:
                    raise CalendarBusy()
            return "sim-%d" % db.ex('INSERT INTO cal_events(business_id,ev_key,summary,start,"end") VALUES(?,?,?,?,?)', (bid, key, summary, start, end))


simulada = SimulatedCalendar()


def cal(bid):
    """Agenda del negocio: Google si la has conectado y asignado a este negocio; si no, la simulada."""
    from . import gcal
    if gcal.calendario_negocio(bid) and gcal.estado()["conectado"]:
        return gcal.google
    return simulada


def mode_for(bid):
    return cal(bid).mode


def _service(content, name):
    return next((s for s in content["services"] if s["name"] == name), None)


def slots(bid, day, service):
    s = sitebuilder.get_site(bid)
    if not s:
        return []
    svc = _service(s["content"], service)
    try:
        d = date.fromisoformat(day)
    except ValueError:
        return []
    h = s["content"]["contact"]["hours"]
    if not svc or d.weekday() not in h["days"]:
        return []
    t = datetime.combine(d, datetime.strptime(h["open"], "%H:%M").time())
    end = datetime.combine(d, datetime.strptime(h["close"], "%H:%M").time())
    dur = timedelta(minutes=svc["minutes"])
    busy = [(e["start"], e["end"]) for e in cal(bid).busy(bid, day)]
    out, now = [], datetime.now()
    while t + dur <= end:
        a, b = t.strftime(FMT), (t + dur).strftime(FMT)
        if t > now and not any(a < be and b > bs for bs, be in busy):
            out.append(t.strftime("%H:%M"))
        t += timedelta(minutes=STEP)
    return out


def book(bid, d):
    """Devuelve (código HTTP, dict)."""
    with db.LOCK:
        key = str(d.get("request_id") or "")[:64]
        if not key:
            return 400, {"ok": False, "error": "Falta el identificador de la solicitud."}
        old = db.q("SELECT * FROM bookings WHERE business_id=? AND req_key=?", (bid, key))
        if old:
            if old[0]["status"] != "confirmada":
                return 409, {"ok": False, "error": "Esa reserva fue cancelada. Haz una nueva."}
            return 200, {"ok": True, "repeated": True, "booking": old[0], "simulated": old[0]["event_id"].startswith("sim-")}
        if d.get("consent") is not True:
            return 400, {"ok": False, "error": "Debes aceptar el tratamiento de tus datos para reservar."}
        s = sitebuilder.get_site(bid)
        name, phone = str(d.get("name") or "").strip()[:80], str(d.get("phone") or "")
        if not s or not name or len(db.digits(phone)) < 7:
            return 400, {"ok": False, "error": "Indica tu nombre y un teléfono válido."}
        svc = _service(s["content"], d.get("service"))
        if not svc:
            return 400, {"ok": False, "error": "Servicio no válido."}
        try:
            ya = cal(bid).existe(bid, key)       # la agenda ya tiene esta solicitud (p. ej. se cortó antes de anotarla)
            libres = [] if ya else slots(bid, str(d.get("date")), svc["name"])
        except Exception as e:
            return 503, {"ok": False, "error": "No se ha podido consultar la agenda (%s). La reserva NO está confirmada." % e}
        if not ya and str(d.get("time")) not in libres:
            return 409, {"ok": False, "error": "Ese hueco ya no está disponible. Elige otro."}
        start = "%sT%s" % (d["date"], d["time"])
        end = (datetime.strptime(start, FMT) + timedelta(minutes=svc["minutes"])).strftime(FMT)
        try:
            ev = cal(bid).create_event(bid, key, "%s - %s" % (svc["name"], name), start, end)
        except CalendarBusy:
            return 409, {"ok": False, "error": "Ese hueco acaba de ocuparse. Elige otro."}
        except Exception as e:
            return 503, {"ok": False, "error": "No se ha podido guardar en la agenda (%s). La reserva NO está confirmada." % e}
        bid_row = db.ex('INSERT INTO bookings(business_id,req_key,name,phone,service,start,"end",status,event_id) VALUES(?,?,?,?,?,?,?,?,?)',
                        (bid, key, name, phone, svc["name"], start, end, "confirmada", ev))
        return 200, {"ok": True, "simulated": ev.startswith("sim-"), "booking": db.q("SELECT * FROM bookings WHERE id=?", (bid_row,))[0]}


def list_bookings(bid):
    return db.q("SELECT * FROM bookings WHERE business_id=? ORDER BY start", (bid,))


def cancel(bid, booking_id):
    """Cancela una reserva del negocio y libera el hueco en la agenda."""
    with db.LOCK:
        r = db.q("SELECT * FROM bookings WHERE id=? AND business_id=?", (booking_id, bid))
        if not r:
            raise LookupError("Reserva no encontrada.")
        from . import gcal
        (simulada if r[0]["event_id"].startswith("sim-") else gcal.google).delete_event(bid, r[0]["req_key"])
        db.ex("UPDATE bookings SET status='cancelada' WHERE id=?", (booking_id,))
