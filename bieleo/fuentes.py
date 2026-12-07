"""Fuentes de negocios que añades tú. Tres tipos:
 - pegar: pegas una lista (nombre; dirección; teléfono; web; barrio; actividad)
 - csv:   un archivo CSV en data/fuentes/ con las columnas que tú indiques
 - json:  una API que devuelva JSON (tu propia clave, si la necesita, se guarda cifrada)
Todos los datos salen marcados con el nombre de la fuente; nada se da por cierto sin comprobar."""
import csv
import json
import re
import urllib.parse
import urllib.request
from datetime import date

from . import barrios, censo, db, radar, secretos

CAMPOS = {"nombre": ["nom_local", "nom_comercial", "nombre", "name", "rotul", "empresa", "negocio"], "actividad": ["activitat", "actividad", "categoria", "category", "sector", "tipo"],
          "direccion": ["direccio", "direccion", "adreca", "address", "calle", "carrer"], "barrio": ["barri", "barrio", "neighbourhood", "zona"],
          "telefono": ["telefon", "telefono", "phone", "tel", "movil"], "email": ["email", "correo", "mail"], "web": ["web", "url", "website", "pagina"],
          "lat": ["latitud", "latitude", "lat"], "lon": ["longitud", "longitude", "lon", "lng"]}


def http_json(url, headers=None, timeout=20):
    """Los tests sustituyen esta función."""
    req = urllib.request.Request(url, headers=dict({"User-Agent": radar.UA, "Accept": "application/json"}, **(headers or {})))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def carpeta():
    d = db.DATA / "fuentes"
    d.mkdir(parents=True, exist_ok=True)
    return d


def listar():
    out = []
    for f in db.q("SELECT * FROM fuentes ORDER BY id"):
        cfg = json.loads(f["config"] or "{}")
        out.append({"id": f["id"], "nombre": f["nombre"], "tipo": f["tipo"], "filas": db.q("SELECT COUNT(*) n FROM fuente_filas WHERE fuente_id=?", (f["id"],))[0]["n"],
                    "url": cfg.get("url", ""), "archivo": cfg.get("archivo", "")})
    return out


def borrar(fid):
    db.ex("DELETE FROM fuentes WHERE id=?", (fid,))
    secretos.borrar("fuente_%d" % fid)


def detectar(cab):
    norm = [db.words(h).replace(" ", "_") for h in cab]
    mapa = {}
    for campo, claves in CAMPOS.items():
        for k in claves:
            hit = [i for i, h in enumerate(norm) if (h == k or k in h) and cab[i] not in mapa.values()]
            if hit:
                mapa[campo] = cab[hit[0]]
                break
    return mapa


def _num(t):
    try:
        return float(str(t).replace(",", "."))
    except (ValueError, TypeError):
        return None


def _insertar(fid, filas):
    with db.LOCK:
        c = db._c()
        try:
            c.executemany("INSERT INTO fuente_filas(fuente_id,nombre,actividad,direccion,barrio,telefono,email,web,lat,lon) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          [(fid, *f) for f in filas])
            c.commit()
        finally:
            c.close()


def _fila(g):
    return (g("nombre"), g("actividad"), g("direccion"), g("barrio"), g("telefono"), g("email"), g("web"), _num(g("lat")), _num(g("lon")))


def crear_pegar(nombre, texto):
    filas = []
    for ln in texto.splitlines():
        p = [x.strip() for x in re.split(r";|\t", ln)]
        if p and p[0]:
            p += [""] * (6 - len(p))
            filas.append((p[0], p[5], p[1], p[4], p[2], "", p[3], None, None))
    if not filas:
        raise ValueError("No hay ninguna línea. Formato: nombre; dirección; teléfono; web; barrio; actividad")
    fid = db.ex("INSERT INTO fuentes(nombre,tipo) VALUES(?,'pegar')", (nombre[:40],))
    _insertar(fid, filas)
    return fid


def archivos_csv():
    return sorted(p.name for p in carpeta().glob("*.csv"))


def cabeceras_csv(archivo):
    p = carpeta() / archivo
    if p.parent != carpeta() or not p.is_file():
        raise ValueError("Archivo no encontrado en la carpeta de fuentes.")
    for enc in ("utf-8-sig", "latin-1"):
        try:
            f = open(p, encoding=enc, newline="")
            f.read(100000)
            f.seek(0)
            break
        except UnicodeDecodeError:
            continue
    with f:
        r = censo._lector(f)
        cab = next(r)
        muestra = [x for _, x in zip(range(3), r)]
    return {"cabeceras": cab, "muestra": muestra, "detectado": detectar(cab)}


def crear_csv(nombre, archivo, mapa):
    if "nombre" not in mapa:
        raise ValueError("Indica al menos la columna del nombre del negocio.")
    info = cabeceras_csv(archivo)
    fid = db.ex("INSERT INTO fuentes(nombre,tipo,config) VALUES(?,?,?)", (nombre[:40], "csv", json.dumps({"archivo": archivo})))
    p = carpeta() / archivo
    enc = "utf-8-sig"
    try:
        p.read_text(encoding=enc)
    except UnicodeDecodeError:
        enc = "latin-1"
    with open(p, encoding=enc, newline="") as f:
        r = censo._lector(f)
        cab = next(r)
        ix = {k: cab.index(v) for k, v in mapa.items() if v in cab}
        lote = []
        for row in r:
            g = lambda k: row[ix[k]].strip() if k in ix and ix[k] < len(row) else ""
            if g("nombre"):
                lote.append(_fila(g))
            if len(lote) >= 5000:
                _insertar(fid, lote)
                lote = []
        _insertar(fid, lote)
    return fid


def crear_json(nombre, d):
    url = str(d.get("url", "")).strip()
    if not url.startswith("https://") or not d.get("ruta_lista") or not (d.get("campos") or {}).get("nombre"):
        raise ValueError("Hace falta una dirección https://, la ruta de la lista de resultados y el campo del nombre.")
    cfg = {"url": url, "ruta_lista": str(d["ruta_lista"]), "campos": {k: str(v) for k, v in d["campos"].items() if v},
           "cabecera": str(d.get("cabecera", "")).strip()[:40]}
    fid = db.ex("INSERT INTO fuentes(nombre,tipo,config) VALUES(?,?,?)", (nombre[:40], "json", json.dumps(cfg)))
    if d.get("clave"):
        secretos.guardar("fuente_%d" % fid, str(d["clave"]).strip())
    return fid


def _ruta(obj, ruta):
    for k in str(ruta).split("."):
        if obj is None:
            return None
        obj = obj[int(k)] if isinstance(obj, list) and k.isdigit() else (obj.get(k) if isinstance(obj, dict) else None)
    return obj


def _coincide_actividad(texto, actividad):
    t = db.words(texto) + " "
    return any(p in t for p in censo.ACTIVIDAD_PALABRAS.get(actividad, [])) or bool(re.search(radar.NOMBRES.get(actividad, "$^"), texto, re.I))


def _zona_coincide(zona, barrio):
    """Una fila sin barrio se incluye (no se sabe dónde está); si lo tiene, debe encajar con la zona elegida (en cualquiera de los dos sentidos:
    tu lista puede decir «Gràcia» y tú buscar «la Vila de Gràcia», o al revés)."""
    if not zona or zona.startswith("Todo") or not barrio:
        return True
    bt = db.words(barrio)
    if zona.startswith(barrios.PREFIJO_DISTRITO):
        d = zona[len(barrios.PREFIJO_DISTRITO):]
        nombres = [d] + barrios.DISTRITOS.get(d, [])
        cand = [db.words(barrios._ART.sub("", n.split(",")[0].split(" i ")[0].strip())) for n in nombres]
    else:
        cand = [db.words(v) for v in barrios.variantes(zona)]
    return any(z and (z in bt or (len(bt) >= 4 and bt in z)) for z in cand)


def _a_resultado(f, n, ref, url, hoy):
    campos = {"name": f["nombre"], "address": f.get("direccion", ""), "phone": f.get("telefono", ""), "email": f.get("email", ""), "web_url": f.get("web", "")}
    return {"osm_ref": ref, "name": f["nombre"], "sin_nombre": False, "phone": campos["phone"], "email": campos["email"], "address": campos["address"],
            "web_url": campos["web_url"], "neighborhood": f.get("barrio", ""), "lat": f.get("lat"), "lon": f.get("lon"),
            "web_status": "encontrada" if campos["web_url"] else "sin_comprobar",
            "web_nota": "Figura en tu fuente «%s» (no verificado)." % n if campos["web_url"] else "Tu fuente «%s» no trae web: no significa que no tenga. Compruébalo." % n,
            "sources": {k: {"fuente": n, "url": url, "fecha": hoy} for k, v in campos.items() if v}, "source": "%s (%s, %s)" % (n, ref, hoy),
            "fuente": n, "coincidencia": "categoría"}


def buscar(fid, zona, actividad, limite=300):
    f = db.q("SELECT * FROM fuentes WHERE id=?", (fid,))
    if not f:
        raise ValueError("La fuente ya no existe.")
    f, hoy = f[0], date.today().isoformat()
    cfg = json.loads(f["config"] or "{}")
    if f["tipo"] == "json":
        return _buscar_json(f, cfg, zona, actividad, hoy)
    filas = db.q("SELECT * FROM fuente_filas WHERE fuente_id=?", (fid,))
    out = []
    for r in filas:
        if not _zona_coincide(zona, r["barrio"]):
            continue
        if r["actividad"] and not _coincide_actividad(r["actividad"] + " " + r["nombre"], actividad):
            continue
        out.append(_a_resultado(r, f["nombre"], "fuente%d/%d" % (fid, r["id"]), "", hoy))
        if len(out) >= limite:
            break
    return out


def _buscar_json(f, cfg, zona, actividad, hoy):
    q = {"zona": zona or "Barcelona", "actividad": actividad, "q": "%s %s Barcelona" % (actividad, zona or "")}
    url = cfg["url"]
    for k, v in q.items():
        url = url.replace("{%s}" % k, urllib.parse.quote(v))
    key = secretos.leer("fuente_%d" % f["id"])
    cab = {cfg["cabecera"]: key} if cfg.get("cabecera") and key else {}
    try:
        data = http_json(url, cab)
    except Exception as e:
        raise radar.RadarError("La fuente «%s» no respondió (%s)." % (f["nombre"], type(e).__name__))
    lista = _ruta(data, cfg["ruta_lista"])
    if not isinstance(lista, list):
        raise radar.RadarError("La fuente «%s» respondió, pero no hay una lista en «%s». Revisa la ruta." % (f["nombre"], cfg["ruta_lista"]))
    out = []
    for i, it in enumerate(lista[:300]):
        g = {k: _ruta(it, ruta) for k, ruta in cfg["campos"].items()}
        if not g.get("nombre"):
            continue
        fila = {"nombre": str(g["nombre"]), "direccion": str(g.get("direccion") or ""), "telefono": str(g.get("telefono") or ""), "email": str(g.get("email") or ""),
                "web": str(g.get("web") or ""), "barrio": str(g.get("barrio") or ""), "lat": _num(g.get("lat")), "lon": _num(g.get("lon"))}
        out.append(_a_resultado(fila, f["nombre"], "fuente%d/%d" % (f["id"], i), urllib.parse.urlparse(url)._replace(query="").geturl(), hoy))
    return out
