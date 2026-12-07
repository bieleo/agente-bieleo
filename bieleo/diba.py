"""Fuente: Cens d'activitats i establiments de la Diputació de Barcelona (GIA, datos abiertos, CC BY 4.0).
Recoge las actividades de los ayuntamientos de la provincia que usan la aplicación GIA y han autorizado publicarlas; cada ayuntamiento mantiene sus datos.
Se descarga el CSV a mano (dadesobertes.diba.cat), se copia a data/diba/ y se importa a tu PC. Las columnas se detectan y puedes corregirlas."""
import csv
import re

from . import barrios, censo, db

CAMPOS = {  # campo -> palabras de cabecera (normalizadas), por orden; el orden de los campos importa (los genéricos, al final)
    "municipio": ["nom_ens", "municipi", "municipio", "poblacio", "localitat", "ens"],
    "barrio": ["nom_barri", "barri", "barrio", "nucli"],
    "tipus_via": ["tipus_via", "tipus_carrer", "sigla_via"], "nom_via": ["nom_via", "nom_carrer", "nombre_via"],
    "numero": ["numero", "num_portal", "portal", "num"], "cp": ["codi_postal", "cp", "postal"],
    "direccion": ["adreca", "direccio", "domicili", "address"],
    "lat": ["latitud", "latitude", "lat"], "lon": ["longitud", "longitude", "lon", "lng"],
    "x": ["x_utm", "utm_x", "coord_x", "x_etrs", "x"], "y": ["y_utm", "utm_y", "coord_y", "y_etrs", "y"],
    "estado": ["estat", "situacio", "estado"],
    "actividad": ["descripcio_activitat", "descripcio", "activitat", "epigraf", "actividad"],
    "grupo": ["classificacio", "categoria", "sector", "nace", "cnae"],
    "nombre": ["nom_comercial", "nom_establiment", "denominacio", "rao_social", "nom_local", "nombre", "nom"],
}
URL_DATOS = "https://dadesobertes.diba.cat/datasets/cens-dactivitats-i-establiments"
_PREF = re.compile(r"^(ajuntament|ayuntamiento)\s+(de la|de les|dels|del|de|d')\s*", re.I)


def carpeta():
    d = db.DATA / "diba"
    d.mkdir(parents=True, exist_ok=True)
    return d


def archivos():
    return sorted(p.name for p in carpeta().glob("*.csv"))


def _abrir(nombre):
    p = carpeta() / nombre
    if p.parent != carpeta() or not p.is_file():
        raise ValueError("Archivo no encontrado en la carpeta de la Diputació.")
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
    return csv.reader(f, delimiter=";" if muestra.count(";") > muestra.count(",") else ",")


def _casa(h, k):
    return h == k or h.startswith(k + "_") or (len(k) >= 6 and k in h)


def detectar(cab):
    norm = [db.words(h).replace(" ", "_") for h in cab]
    mapa = {}
    for campo, claves in CAMPOS.items():
        for k in claves:
            hit = [i for i, h in enumerate(norm) if _casa(h, k) and cab[i] not in mapa.values() and not (campo in ("nombre", "grupo") and "activ" in h)]
            if hit:
                mapa[campo] = cab[hit[0]]
                break
    return mapa


def cabeceras(nombre):
    with _abrir(nombre) as f:
        r = _lector(f)
        cab = next(r)
        muestra = [x for _, x in zip(range(3), r)]
    return {"cabeceras": cab, "muestra": muestra, "detectado": detectar(cab)}


def limpiar_municipio(t):
    return _PREF.sub("", (t or "").strip()).strip()


def importar(nombre, mapa):
    if "actividad" not in mapa or "municipio" not in mapa:
        raise ValueError("Hace falta al menos la columna de la actividad y la del municipio.")
    m = re.search(r"20\d\d", nombre)
    fecha = m.group(0) if m else ""
    db.ex("DELETE FROM diba")
    n, lote = 0, []
    with _abrir(nombre) as f:
        r = _lector(f)
        cab = next(r)
        ix = {k: cab.index(v) for k, v in mapa.items() if v in cab}
        for row in r:
            g = lambda k: row[ix[k]].strip() if k in ix and ix[k] < len(row) else ""
            lat, lon = censo._num(g("lat")), censo._num(g("lon"))
            if (lat is None or lon is None) and g("x") and g("y"):
                x, y = censo._num(g("x")), censo._num(g("y"))
                if x and y:
                    lat, lon = censo.utm_a_latlon(x, y)
            dire = g("direccion") or " ".join(p for p in (g("tipus_via"), g("nom_via"), g("numero")) if p)
            lote.append((g("nombre"), g("actividad"), g("grupo"), dire, g("barrio"), limpiar_municipio(g("municipio")), g("cp"), lat, lon, g("estado"), fecha))
            if len(lote) >= 5000:
                _guardar(lote)
                n += len(lote)
                lote = []
    _guardar(lote)
    n += len(lote)
    db.set_setting("diba_info", "%s|%s" % (nombre, fecha))
    db.log("buscador", "Censo de la Diputació importado", detail="%d establecimientos de %s" % (n, nombre))
    return n


def _guardar(lote):
    if lote:
        with db.LOCK:
            c = db._c()
            try:
                c.executemany("INSERT INTO diba(nombre,actividad,grupo,direccion,barrio,municipio,cp,lat,lon,estado,fecha) VALUES(?,?,?,?,?,?,?,?,?,?,?)", lote)
                c.commit()
            finally:
                c.close()


def estado():
    n = db.q("SELECT COUNT(*) n FROM diba")[0]["n"]
    info = db.get_setting("diba_info").split("|") + ["", ""]
    return {"filas": n, "archivo": info[0], "fecha": info[1], "carpeta": str(carpeta()), "archivos": archivos(), "url": URL_DATOS}


def municipios():
    return [r["municipio"] for r in db.q("SELECT municipio, COUNT(*) n FROM diba WHERE municipio<>'' GROUP BY municipio ORDER BY municipio")]


def buscar(zona, actividad, municipio="Barcelona", limite=300):
    from .fuentes import _coincide_actividad
    muni = db.words(municipio or "Barcelona")
    rows = [r for r in db.q("SELECT * FROM diba") if db.words(r["municipio"]) == muni]
    if zona and not zona.startswith("Todo"):
        if zona.startswith(barrios.PREFIJO_DISTRITO):
            return []          # los distritos son de la ciudad de Barcelona; este censo se filtra por municipio y barrio
        cand = [db.words(v) for v in barrios.variantes(zona)]
        rows = [r for r in rows if any(z and (z in db.words(r["barrio"]) or z in db.words(r["direccion"])) for z in cand)]
    out, fecha = [], estado()["fecha"]
    for r in rows:
        if not _coincide_actividad(r["actividad"] + " " + r["grupo"] + " " + r["nombre"], actividad):
            continue
        sin_nombre = not r["nombre"]
        ref = "diba/%d" % r["id"]
        h = {"fuente": "Censo de la Diputació de Barcelona (GIA)", "url": URL_DATOS, "fecha": fecha or "fecha desconocida"}
        src = {"actividad": h, "address": h}
        if not sin_nombre:
            src["name"] = h
        out.append({"osm_ref": ref, "name": r["nombre"] or "Sin nombre · %s" % r["actividad"], "sin_nombre": sin_nombre, "phone": "", "email": "",
                    "address": ", ".join(x for x in (r["direccion"], r["cp"]) if x), "web_url": "", "neighborhood": r["barrio"], "lat": r["lat"], "lon": r["lon"],
                    "web_status": "sin_comprobar", "web_nota": "Este censo no incluye teléfono ni web: no se sabe si tiene. Compruébalo antes de afirmarlo.",
                    "sources": src, "source": "Censo Diputació %s (%s) %s" % (fecha or "s/f", ref, r["estado"]), "fuente": "Diputació BCN", "coincidencia": "categoría",
                    "aviso_dato": "Lo mantiene cada ayuntamiento (dato de %s): puede haber cambiado o cerrado." % (fecha or "fecha desconocida")})
        if len(out) >= limite:
            break
    return out
