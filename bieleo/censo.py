"""Segunda fuente del radar: Censo de locales en planta baja del Ajuntament de Barcelona (Open Data BCN, CC BY 4.0).
Se descarga el CSV a mano (14-34 MB), se copia a data/censo/ y se importa a una tabla local. Funciona sin internet.
Como no todos los CSV usan las mismas columnas, se detectan solas y se pueden corregir antes de importar."""
import csv
import math
import re

from . import barrios, db

CAMPOS = {  # campo -> palabras que identifican la columna (cabeceras normalizadas), por orden de preferencia
    "nombre": ["nom_local", "nom_comercial", "nom_establiment", "nombre_local", "rotul", "nombre", "nom_"],
    "actividad": ["nom_principal_activitat", "nom_activitat", "activitat", "actividad"],
    "grupo": ["nom_grup_activitat", "grup_activitat", "nom_sector_activitat", "sector"],
    "direccion": ["direccio_unica", "direccio", "adreca", "adrec", "carrer", "direccion"],
    "barrio": ["nom_barri", "barri", "barrio"],
    "distrito": ["nom_districte", "districte", "distrito"],
    "lat": ["latitud", "latitude", "lat"], "lon": ["longitud", "longitude", "lon"],
    "x": ["x_utm", "utm_x", "coord_x", "x_etrs"], "y": ["y_utm", "utm_y", "coord_y", "y_etrs"],
    "estado": ["desc_tipus_situacio", "situacio", "estat", "estado"],
}
ACTIVIDAD_PALABRAS = {
    "Peluquería": ["perruquer", "barber", "cabell", "pelu"], "Centro de estética": ["estetica", "bellesa", "massatge", "manicura", "depilacio"],
    "Restaurante": ["restaurant", "menjar", "cuina"], "Bar / cafetería": ["bar ", "cafeteri", "cervesser", "granja", "bars"],
    "Gimnasio": ["gimnas", "fitness"], "Dentista": ["dentis", "odontol"], "Fisioterapia": ["fisioter", "osteopat", "quiropract"],
    "Veterinario": ["veterin"], "Panadería": ["fleca", "pastisser", "forn de pa", "panader"], "Floristería": ["floristeri", "flors"],
    "Tienda de ropa": ["roba", "vestir", "moda", "calcat"], "Taller mecánico": ["taller", "mecanic", "automoci", "pneumatic"],
    "Inmobiliaria": ["immobiliari", "finques", "immoble"],
}


def carpeta():
    d = db.DATA / "censo"
    d.mkdir(parents=True, exist_ok=True)
    return d


def archivos():
    return sorted(p.name for p in carpeta().glob("*.csv"))


def _abrir(nombre):
    p = carpeta() / nombre
    if p.parent != carpeta() or not p.is_file():
        raise ValueError("Archivo no encontrado en la carpeta del censo.")
    for enc in ("utf-8-sig", "latin-1"):
        try:
            with open(p, encoding=enc) as f:
                f.read(200000)
            return open(p, encoding=enc, newline="")
        except UnicodeDecodeError:
            continue
    raise ValueError("No se pudo leer el archivo (codificación desconocida).")


def _lector(f):
    muestra = f.read(4096)
    f.seek(0)
    delim = ";" if muestra.count(";") > muestra.count(",") else ","
    return csv.reader(f, delimiter=delim)


def detectar(cabeceras):
    norm = [db.words(h).replace(" ", "_") for h in cabeceras]
    mapa = {}
    for campo, claves in CAMPOS.items():
        for clave in claves:
            hit = [i for i, h in enumerate(norm) if h == clave] or [i for i, h in enumerate(norm) if clave in h and not (campo in ("nombre",) and "activ" in h)]
            hit = [i for i in hit if i not in mapa.values()]
            if hit:
                mapa[campo] = cabeceras[hit[0]]
                break
    return mapa


def cabeceras(nombre):
    with _abrir(nombre) as f:
        r = _lector(f)
        cab = next(r)
        muestra = [row for _, row in zip(range(3), r)]
    return {"cabeceras": cab, "muestra": muestra, "detectado": detectar(cab)}


def utm_a_latlon(E, N, zona=31):
    a, f, k0 = 6378137.0, 1 / 298.257223563, 0.9996
    e2 = f * (2 - f)
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    ep2 = e2 / (1 - e2)
    x, mu = E - 500000.0, (N / k0) / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    p1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu) + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
          + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    C1, T1 = ep2 * math.cos(p1) ** 2, math.tan(p1) ** 2
    N1 = a / math.sqrt(1 - e2 * math.sin(p1) ** 2)
    R1 = a * (1 - e2) / (1 - e2 * math.sin(p1) ** 2) ** 1.5
    D = x / (N1 * k0)
    lat = p1 - (N1 * math.tan(p1) / R1) * (D ** 2 / 2 - (5 + 3 * T1 + 10 * C1 - 4 * C1 ** 2 - 9 * ep2) * D ** 4 / 24
                                          + (61 + 90 * T1 + 298 * C1 + 45 * T1 ** 2 - 252 * ep2 - 3 * C1 ** 2) * D ** 6 / 720)
    lon = math.radians((zona - 1) * 6 - 180 + 3) + (D - (1 + 2 * T1 + C1) * D ** 3 / 6 + (5 - 2 * C1 + 28 * T1 - 3 * C1 ** 2 + 8 * ep2 + 24 * T1 ** 2) * D ** 5 / 120) / math.cos(p1)
    return math.degrees(lat), math.degrees(lon)


def _num(t):
    try:
        return float(str(t).replace(",", "."))
    except ValueError:
        return None


def importar(nombre, mapa):
    if "actividad" not in mapa or not ("lat" in mapa and "lon" in mapa or "x" in mapa and "y" in mapa or "direccion" in mapa):
        raise ValueError("Hace falta al menos la columna de actividad y la ubicación (coordenadas o dirección).")
    m = re.search(r"20\d\d", nombre)
    anio = m.group(0) if m else ""
    db.ex("DELETE FROM censo")
    n, lote = 0, []
    with _abrir(nombre) as f:
        r = _lector(f)
        cab = next(r)
        ix = {k: cab.index(v) for k, v in mapa.items() if v in cab}
        for row in r:
            g = lambda k: row[ix[k]].strip() if k in ix and ix[k] < len(row) else ""
            lat, lon = _num(g("lat")), _num(g("lon"))
            if (lat is None or lon is None) and g("x") and g("y"):
                x, y = _num(g("x")), _num(g("y"))
                if x and y:
                    lat, lon = utm_a_latlon(x, y)
            lote.append((g("nombre"), g("actividad"), g("grupo"), g("direccion"), g("barrio"), g("distrito"), lat, lon, g("estado"), anio))
            if len(lote) >= 5000:
                _guardar(lote)
                n += len(lote)
                lote = []
    _guardar(lote)
    n += len(lote)
    db.set_setting("censo_info", "%s|%s" % (nombre, anio))
    db.log("buscador", "Censo importado", detail="%d locales de %s" % (n, nombre))
    return n


def _guardar(lote):
    if lote:
        with db.LOCK:
            c = db._c()
            try:
                c.executemany("INSERT INTO censo(nombre,actividad,grupo,direccion,barrio,distrito,lat,lon,estado,anio) VALUES(?,?,?,?,?,?,?,?,?,?)", lote)
                c.commit()
            finally:
                c.close()


def estado():
    n = db.q("SELECT COUNT(*) n FROM censo")[0]["n"]
    info = db.get_setting("censo_info").split("|") + ["", ""]
    return {"filas": n, "archivo": info[0], "anio": info[1], "carpeta": str(carpeta()), "archivos": archivos()}


def buscar(zona, actividad, limite=300):
    palabras = ACTIVIDAD_PALABRAS.get(actividad, [])
    rows = _filtrar(zona)
    out, anio = [], estado()["anio"]
    for r in rows:
        txt = db.words(r["actividad"] + " " + r["grupo"]) + " "
        if not any(p in txt for p in palabras):
            continue
        sin_nombre = not r["nombre"]
        ref = "censo/%d" % r["id"]
        hoy = {"fuente": "Censo de locales del Ajuntament de Barcelona", "url": "https://opendata-ajuntament.barcelona.cat/data/dataset/cens-locals-planta-baixa-act-economica", "fecha": anio or "fecha desconocida"}
        src = {"actividad": hoy, "address": hoy}
        if not sin_nombre:
            src["name"] = hoy
        out.append({"osm_ref": ref, "name": r["nombre"] or "Sin nombre · %s" % r["actividad"], "sin_nombre": sin_nombre, "phone": "", "email": "",
                    "address": r["direccion"], "web_url": "", "neighborhood": r["barrio"], "lat": r["lat"], "lon": r["lon"],
                    "web_status": "sin_comprobar",
                    "web_nota": "El censo no incluye teléfono ni web: no se sabe si tiene. Compruébalo antes de afirmarlo.",
                    "sources": src, "source": "Censo BCN %s (%s) %s" % (anio or "s/f", ref, r["estado"]), "fuente": "Censo BCN",
                    "coincidencia": "categoría", "estado_censo": r["estado"],
                    "aviso_dato": "Dato de %s: el negocio puede haber cambiado o cerrado." % (anio or "fecha desconocida")})
        if len(out) >= limite:
            break
    return out


def _filtrar(zona):
    rows = db.q("SELECT * FROM censo")
    if not zona or zona.startswith("Todo"):
        return rows
    if zona.startswith(barrios.PREFIJO_DISTRITO):
        z = db.words(zona[len(barrios.PREFIJO_DISTRITO):])
        return [r for r in rows if z and z in db.words(r["distrito"])]
    for v in barrios.variantes(zona):
        z = db.words(v)
        hit = [r for r in rows if z and z in db.words(r["barrio"])]
        if hit:
            return hit
    return []
