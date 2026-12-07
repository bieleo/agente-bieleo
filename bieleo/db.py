"""Base de datos local (SQLite) y CRM. Cada consulta lleva siempre business_id: los datos de cada negocio no se mezclan."""
import json
import math
import re
import shutil
import sqlite3
import threading
import unicodedata
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
LOCK = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS businesses(id INTEGER PRIMARY KEY, name TEXT NOT NULL, activity TEXT DEFAULT '', neighborhood TEXT DEFAULT '', address TEXT DEFAULT '', phone TEXT DEFAULT '', email TEXT DEFAULT '', web_status TEXT DEFAULT 'sin_comprobar', web_url TEXT DEFAULT '', source TEXT DEFAULT 'manual', stage TEXT DEFAULT 'nuevo', lat REAL, lon REAL, osm_ref TEXT DEFAULT '', sources TEXT DEFAULT '{}', created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS contacts(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE, name TEXT, role TEXT, phone TEXT, email TEXT);
CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE, kind TEXT DEFAULT 'nota', text TEXT, due TEXT DEFAULT '', done INTEGER DEFAULT 0, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS google_ficha_refs(business_id INTEGER PRIMARY KEY REFERENCES businesses(id) ON DELETE CASCADE,nombre TEXT NOT NULL,direccion TEXT NOT NULL,url TEXT NOT NULL,confirmada TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE, run_id TEXT, key TEXT, agent TEXT, title TEXT, status TEXT DEFAULT 'pendiente', deps TEXT DEFAULT '[]', result TEXT DEFAULT '{}', error TEXT DEFAULT '', updated TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS sites(business_id INTEGER PRIMARY KEY REFERENCES businesses(id) ON DELETE CASCADE, content TEXT, version INTEGER);
CREATE TABLE IF NOT EXISTS site_versions(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE, version INTEGER, content TEXT, note TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS bookings(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE, req_key TEXT, name TEXT, phone TEXT, service TEXT, start TEXT, "end" TEXT, status TEXT, event_id TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(business_id, req_key));
CREATE TABLE IF NOT EXISTS cal_events(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE, ev_key TEXT, summary TEXT, start TEXT, "end" TEXT, UNIQUE(business_id, ev_key));
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS learnings(id INTEGER PRIMARY KEY, agent TEXT, business_id INTEGER REFERENCES businesses(id) ON DELETE CASCADE, sector TEXT DEFAULT '', scope TEXT DEFAULT 'negocio', path TEXT, value TEXT, why TEXT, status TEXT DEFAULT 'propuesta', created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS activity_log(id INTEGER PRIMARY KEY, agent TEXT, title TEXT, status TEXT, detail TEXT DEFAULT '', business_id INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS assistants(business_id INTEGER PRIMARY KEY REFERENCES businesses(id) ON DELETE CASCADE, config TEXT, active INTEGER DEFAULT 0, updated TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS conversations(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE, channel TEXT, contact TEXT, state TEXT DEFAULT '{}', status TEXT DEFAULT 'abierta', updated TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE, role TEXT, text TEXT, ext_id TEXT DEFAULT '', created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS diagnosticos(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE, data TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS censo(id INTEGER PRIMARY KEY, nombre TEXT, actividad TEXT, grupo TEXT, direccion TEXT, barrio TEXT, distrito TEXT, lat REAL, lon REAL, estado TEXT, anio TEXT);
CREATE TABLE IF NOT EXISTS chat_msgs(id INTEGER PRIMARY KEY, agent TEXT, role TEXT, text TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS fuentes(id INTEGER PRIMARY KEY, nombre TEXT, tipo TEXT, config TEXT DEFAULT '{}', creada TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS fuente_filas(id INTEGER PRIMARY KEY, fuente_id INTEGER NOT NULL REFERENCES fuentes(id) ON DELETE CASCADE, nombre TEXT, actividad TEXT, direccion TEXT, barrio TEXT, telefono TEXT, email TEXT, web TEXT, lat REAL, lon REAL);
CREATE TABLE IF NOT EXISTS creatividades(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE, tipo TEXT, nombre TEXT, data TEXT, updated TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS diba(id INTEGER PRIMARY KEY, nombre TEXT, actividad TEXT, grupo TEXT, direccion TEXT, barrio TEXT, municipio TEXT, cp TEXT, lat REAL, lon REAL, estado TEXT, fecha TEXT);
CREATE TABLE IF NOT EXISTS overture_places(id TEXT PRIMARY KEY, nombre TEXT, categoria TEXT, grupo TEXT, direccion TEXT, web TEXT, telefono TEXT, lat REAL, lon REAL, estado TEXT, fecha TEXT, origen TEXT);
CREATE INDEX IF NOT EXISTS overture_coords ON overture_places(lat,lon);
CREATE TABLE IF NOT EXISTS radar_revision_web(ref TEXT PRIMARY KEY, url TEXT NOT NULL, data TEXT NOT NULL, revisada TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS site_export_reviews(business_id INTEGER PRIMARY KEY REFERENCES sites(business_id) ON DELETE CASCADE, version INTEGER NOT NULL, fingerprint TEXT NOT NULL, modo_reserva TEXT NOT NULL, enlace_reserva TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS propuestas_8b(business_id INTEGER PRIMARY KEY REFERENCES businesses(id) ON DELETE CASCADE, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS demos_privadas(business_id INTEGER PRIMARY KEY REFERENCES businesses(id) ON DELETE CASCADE, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recomendacion_manual(business_id INTEGER PRIMARY KEY REFERENCES businesses(id) ON DELETE CASCADE, texto TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ficha_publica(business_id INTEGER PRIMARY KEY REFERENCES businesses(id) ON DELETE CASCADE, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS impacto_ficha(business_id INTEGER PRIMARY KEY REFERENCES businesses(id) ON DELETE CASCADE, estado TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS impacto_historial(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE, grupo TEXT NOT NULL, respaldo TEXT NOT NULL, fecha TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS http_cache(k TEXT PRIMARY KEY, body TEXT, fetched TEXT DEFAULT CURRENT_TIMESTAMP);
"""

BF = ["name", "activity", "neighborhood", "address", "phone", "email", "web_status", "web_url", "source", "stage", "osm_ref"]
STAGES = ("nuevo", "contactado", "propuesta", "cliente", "descartado")
LIST_COLS = "id,name,activity,neighborhood,address,phone,email,web_status,web_url,source,stage,lat,lon,osm_ref"
WEB_STATUS = ("encontrada", "no_encontrada", "sin_comprobar")
NOTE_KINDS = ("nota", "propuesta", "seguimiento")


def _c():
    DATA.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DATA / "bieleo.db", timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def init():
    with LOCK:
        c = _c()
        try:
            c.executescript(SCHEMA)
            for table, col, ddl in (("businesses", "stage", "TEXT DEFAULT 'nuevo'"), ("businesses", "lat", "REAL"), ("businesses", "lon", "REAL"),
                                    ("businesses", "osm_ref", "TEXT DEFAULT ''"), ("businesses", "sources", "TEXT DEFAULT '{}'"), ("notes", "done", "INTEGER DEFAULT 0")):
                if col not in [r["name"] for r in c.execute("PRAGMA table_info(%s)" % table)]:
                    c.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, col, ddl))
            c.commit()
        finally:
            c.close()


def q(sql, a=()):
    with LOCK:
        c = _c()
        try:
            return [dict(r) for r in c.execute(sql, a).fetchall()]
        finally:
            c.close()


def ex(sql, a=()):
    with LOCK:
        c = _c()
        try:
            cur = c.execute(sql, a)
            c.commit()
            return cur.lastrowid
        finally:
            c.close()


def get_setting(k, default=""):
    r = q("SELECT v FROM settings WHERE k=?", (k,))
    return r[0]["v"] if r else default


def set_setting(k, v):
    ex("INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))


def norm(s):
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


def digits(s):
    return re.sub(r"\D", "", s or "")


# Solo referencias duraderas del proveedor. Los números de fila de los CSV/API
# propios y de censos pueden cambiar con un nuevo volcado.
_REF_NEGOCIO = re.compile(r"(?:node|way|relation)/[0-9]{1,20}|(?:overture|fsq)/[a-zA-Z0-9_-]{1,100}")
_VIAS = {
    "c": "carrer", "carrer": "carrer", "calle": "carrer", "cl": "carrer",
    "pl": "placa", "plaza": "placa", "placa": "placa", "pza": "placa",
    "av": "avinguda", "avda": "avinguda", "avenida": "avinguda", "avinguda": "avinguda",
    "pg": "passeig", "passeig": "passeig", "paseo": "passeig",
    "rbla": "rambla", "rambla": "rambla",
}
_NUMERO = r"[0-9]{1,4}(?:\s*[a-z])?(?:\s*[-/]\s*[0-9]{1,4}(?:\s*[a-z])?)?"


def referencia_estable(v):
    ref = str(v or "").strip()
    return ref if _REF_NEGOCIO.fullmatch(ref) else ""


def direccion_sucursal(addr):
    """Clave comprobable de calle y portal, o None cuando falta uno de ellos."""
    if not addr:
        return None
    t = unicodedata.normalize("NFD", str(addr)).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"(?<!\d)\d{5}(?!\d).*", "", t)
    t = re.sub(r"\s+barcelona(?:\s+(?:espana|spain))?\s*$", "", t)
    segmentos = [x.strip() for x in t.split(",") if x.strip()]
    if not segmentos:
        return None
    via = segmentos[0]
    if len(segmentos) > 1 and re.fullmatch(_NUMERO, segmentos[1]):
        via += " " + segmentos[1]
    via = re.sub(r"\b(n(?:um(?:ero)?)?\.?\s*[o.]?\s*)#", "", via)
    via = re.sub(r"\b(?:nro|num(?:ero)?)\.?\s+(?=[0-9])", "", via)
    via = re.sub(r"^(c|cl|pl|pza|av|avda|pg|rbla)\s*[./]\s*", r"\1 ", via)
    m = re.fullmatch(rf"(.+?)\s+({_NUMERO})(?:\s+(?:local|bajo|baix|principal|planta)\b.*)?", via.strip())
    if not m:
        return None
    calle, numero = m.groups()
    parts = words(calle).split()
    if not parts or not any(c.isalpha() for c in calle):
        return None
    if parts[0] in _VIAS:
        parts[0] = _VIAS[parts[0]]
        if len(parts) > 2 and parts[1] in ("de", "del", "d"):
            del parts[1]
    if len(parts) == 1 and parts[0] in _VIAS.values():
        return None
    numero = re.sub(r"\s+", "", numero).replace("/", "-")
    numero = re.sub(r"(?<![0-9])0+(?=[0-9])", "", numero)
    return " ".join(parts), numero


def _ambito_direccion(addr):
    t = unicodedata.normalize("NFD", str(addr)).encode("ascii", "ignore").decode().lower()
    cp = re.search(r"(?<![0-9])([0-9]{5})(?![0-9])", t)
    partes = t[cp.end():].split(",") if cp else t.split(",")[1:]
    lugar = ""
    for p in reversed(partes):
        p = words(p)
        if p in ("barcelona", "bcn"):
            lugar = "barcelona"
            break
        if (p and p not in ("espana", "spain", "cataluna", "catalunya") and
                re.fullmatch(r"[a-z .-]+", p) and not re.match(r"(?:local|bajo|baix|principal|planta|duplex)\b", p)):
            lugar = p
            break
    return cp.group(1) if cp else "", lugar


def direcciones_conflictivas(a, b, solo_completas=False):
    a, b = a.get("address"), b.get("address")
    if not (a and str(a).strip() and b and str(b).strip()):
        return False
    ka, kb = direccion_sucursal(a), direccion_sucursal(b)
    if ka and kb:
        pa, la = _ambito_direccion(a)
        pb, lb = _ambito_direccion(b)
        return bool(ka != kb or (pa and pb and pa != pb) or (la and lb and la != lb))
    return not solo_completas and norm(a) != norm(b)


def distancia_sucursal(a, b):
    """Distancia en metros cuando ambos resultados tienen coordenadas válidas."""
    try:
        la, lo, lb, ll = (float(d[k]) for d in (a, b) for k in ("lat", "lon"))
    except (TypeError, ValueError, KeyError, OverflowError):
        return None
    if not (-90 <= la <= 90 and -90 <= lb <= 90 and -180 <= lo <= 180 and -180 <= ll <= 180):
        return None
    dlon = (lo - ll + 180) % 360 - 180
    return math.hypot(dlon * math.cos(math.radians((la + lb) / 2)) * 111320, (la - lb) * 110540)


def misma_sucursal(a, b):
    """Nunca usar nombre o teléfono solo: las cadenas comparten ambos."""
    nombre = norm(a.get("name"))
    if not nombre or nombre != norm(b.get("name")) or direcciones_conflictivas(a, b):
        return False
    ka, kb = direccion_sucursal(a.get("address")), direccion_sucursal(b.get("address"))
    d = distancia_sucursal(a, b)
    if ka and ka == kb:
        # Un portal idéntico no debería proyectarse a otra calle/ciudad.
        return d is None or d < 120
    return d is not None and d < 18


def _clean(d):
    out = {k: str(d.get(k) or "").strip()[:300] for k in BF if k in d}
    if "web_status" in out and out["web_status"] not in WEB_STATUS:
        out["web_status"] = "sin_comprobar"
    if "stage" in out and out["stage"] not in STAGES:
        out["stage"] = "nuevo"
    return out


def find_duplicates(d, exclude=None):
    n, p = norm(d.get("name")), digits(d.get("phone"))
    ref = referencia_estable(d.get("osm_ref"))
    out = []
    for b in q("SELECT * FROM businesses"):
        if b["id"] == exclude:
            continue
        if (ref and referencia_estable(b["osm_ref"]) == ref) or (n and norm(b["name"]) == n) or (p and digits(b["phone"]) == p):
            out.append(b)
    return out


def add_business(d_in, force=False):
    d = _clean(d_in)
    if not d.get("name"):
        return 400, {"error": "El nombre es obligatorio."}
    dups = find_duplicates(d)
    if dups and not force:
        return 409, {"error": "Posible duplicado", "duplicates": dups}
    for k in ("lat", "lon"):
        try:
            d[k] = float(d_in[k])
        except (KeyError, TypeError, ValueError):
            pass
    if d_in.get("sources"):
        d["sources"] = (d_in["sources"] if isinstance(d_in["sources"], str) else json.dumps(d_in["sources"], ensure_ascii=False))[:4000]
    cols = list(d)
    bid = ex("INSERT INTO businesses(%s) VALUES(%s)" % (",".join(cols), ",".join("?" * len(cols))), [d[k] for k in cols])
    return 200, {"id": bid}


def update_business(bid, d):
    d = _clean(d)
    if "name" in d and not d["name"]:
        return 400, {"error": "El nombre es obligatorio."}
    if d:
        ex("UPDATE businesses SET %s WHERE id=?" % ",".join(k + "=?" for k in d), [d[k] for k in d] + [bid])
    return 200, {"id": bid}


def delete_business(bid):
    ex("DELETE FROM businesses WHERE id=?", (bid,))
    shutil.rmtree(DATA / "media" / str(bid), ignore_errors=True)


def get_full(bid):
    b = q("SELECT * FROM businesses WHERE id=?", (bid,))
    if not b:
        return None
    b = b[0]
    b["contacts"] = q("SELECT * FROM contacts WHERE business_id=? ORDER BY id", (bid,))
    b["notes"] = q("SELECT * FROM notes WHERE business_id=? ORDER BY id DESC", (bid,))
    return b


def add_contact(bid, d):
    ex("INSERT INTO contacts(business_id,name,role,phone,email) VALUES(?,?,?,?,?)",
       (bid, *(str(d.get(k) or "").strip()[:200] for k in ("name", "role", "phone", "email"))))


def add_note(bid, d):
    kind = d.get("kind") if d.get("kind") in NOTE_KINDS else "nota"
    text = str(d.get("text") or "").strip()[:2000]
    if text:
        ex("INSERT INTO notes(business_id,kind,text,due) VALUES(?,?,?,?)", (bid, kind, text, str(d.get("due") or "")[:10]))


def list_businesses():
    return q("SELECT %s FROM businesses ORDER BY name" % LIST_COLS)


def log(agent, title, status="hecha", detail="", bid=None):
    ex("INSERT INTO activity_log(agent,title,status,detail,business_id) VALUES(?,?,?,?,?)", (agent, title, status, str(detail)[:500], bid))


def words(s):
    """Texto en minúsculas, sin acentos y con palabras separadas por un espacio (conserva / : para fechas y horas)."""
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9/:. -]", " ", s)).strip()
