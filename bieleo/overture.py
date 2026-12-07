"""Overture Places: import local, gratuita, independiente de Foursquare API."""
import csv
import io
import zipfile
from contextlib import closing

from . import completar, db, fuentes

URL = "https://docs.overturemaps.org/guides/places/"
FIELDS = {"id_overture", "nombre", "categoria_detallada", "direccion", "municipio", "latitud", "longitud", "edicion_overture"}
from .sectores import DETALLADAS, GRUPOS, genericas, tipo_overture


def carpeta():
    d = db.DATA / "overture"
    d.mkdir(parents=True, exist_ok=True)
    return d


def estado():
    return {"filas": db.q("SELECT count(*) n FROM overture_places")[0]["n"],
            "edicion": db.get_setting("overture_edicion"), "carpeta": str(carpeta()),
            "archivos": sorted(p.name for p in carpeta().iterdir() if p.is_file() and p.suffix.lower() in (".csv", ".zip"))}


def importar(archivo):
    d = carpeta().resolve()
    p = (d / str(archivo)).resolve()
    if p.parent != d or p.name != archivo or not p.is_file() or p.suffix.lower() not in (".csv", ".zip"):
        raise ValueError("Selecciona un CSV de Overture o su ZIP de la carpeta indicada.")
    if p.stat().st_size > 200_000_000:
        raise ValueError("El archivo supera el límite de 200 MB.")
    if p.suffix.lower() == ".csv":
        with p.open(encoding="utf-8-sig", newline="") as stream:
            return _leer(stream)
    try:
        with zipfile.ZipFile(p) as z:
            csvs = [f for f in z.infolist() if not f.is_dir() and f.filename.lower().endswith(".csv")]
            if len(csvs) != 1 or csvs[0].file_size > 200_000_000:
                raise ValueError("El ZIP debe contener un solo CSV de Overture de hasta 200 MB.")
            with z.open(csvs[0]) as raw, io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
                return _leer(stream)
    except (zipfile.BadZipFile, RuntimeError) as e:
        raise ValueError("No se pudo leer el ZIP de Overture.") from e


def _leer(stream):
    reader = csv.DictReader(stream)
    if not FIELDS.issubset(reader.fieldnames or []):
        raise ValueError("Faltan columnas del CSV de Overture. No uses aquí el archivo de la Diputación.")
    edicion = ""
    with db.LOCK, closing(db._c()) as conn, conn:
        conn.execute("DELETE FROM overture_places")
        for r in reader:
            def g(k, n=500):
                return str(r.get(k) or "").strip()[:n]
            lat, lon = fuentes._num(g("latitud")), fuentes._num(g("longitud"))
            if not (lat and lon and 41.31 < lat < 41.48 and 2.04 < lon < 2.24 and db.words(g("municipio")) == "barcelona"):
                continue
            if not g("id_overture") or not g("nombre"):
                continue
            e = g("edicion_overture", 30)
            if edicion and edicion != e:
                raise ValueError("El archivo contiene varias ediciones. Importa una cada vez.")
            edicion = e
            conn.execute("INSERT OR REPLACE INTO overture_places VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (
                g("id_overture", 80), g("nombre"), g("categoria_detallada"), g("categoria"), g("direccion"),
                completar.url_publica(g("web").split(" | ")[0]), g("telefonos").split(" | ")[0].lstrip("'"), lat, lon,
                g("estado_actividad"), g("fecha_fuente_principal", 40), g("fuentes", 300)))
        n = conn.execute("SELECT COUNT(*) FROM overture_places").fetchone()[0]
        if not n:
            raise ValueError("No se encontraron fichas válidas para Barcelona ciudad.")
        conn.execute("INSERT OR REPLACE INTO settings(k,v) VALUES('overture_edicion',?)", (edicion,))
    return n


def buscar(actividad, box=None, limite=None, centro=None, edicion=None):
    if actividad not in DETALLADAS:
        return []
    categorias = (*DETALLADAS[actividad], *genericas(actividad))
    grupos = GRUPOS.get(actividad, ())
    sql = "SELECT * FROM overture_places WHERE estado NOT IN ('permanently_closed','temporarily_closed')"
    sql += " AND (categoria IN (%s)" % ",".join("?" for _ in categorias)
    if grupos:
        sql += " OR grupo IN (%s)" % ",".join("?" for _ in grupos)
    sql += ")"
    args = (*categorias, *grupos)
    if box:
        s, w, n, e = box
        sql += " AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?"
        args += (s, n, w, e)
    ed = edicion if edicion is not None else db.get_setting("overture_edicion")
    out = []
    for r in db.q(sql + " ORDER BY nombre COLLATE NOCASE,id", args):
        coincide = tipo_overture(actividad, r["categoria"], r["grupo"], r["nombre"])
        if not coincide:
            continue
        x = fuentes._a_resultado(r, "Overture Places", "overture/" + r["id"], URL, r["fecha"][:10])
        x["coincidencia"] = coincide
        x["aviso_dato"] = "Edición %s · fuente: %s. No verificado en directo." % (ed, r["origen"] or "Overture")
        out.append(x)
        if limite is not None and not centro and len(out) >= limite:
            break
    if centro:
        from .radar import en_circulo
        return en_circulo(out, centro)[:limite]
    return out
