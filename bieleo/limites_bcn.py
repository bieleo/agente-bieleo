"""Límites oficiales de Barcelona (GeoBCN), precargados sin red ni dependencias SIG."""
import json
import math
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from . import barrios

FUENTE = "Ajuntament de Barcelona · GeoBCN (CC BY 4.0)"
URL = "https://datos.gob.es/es/catalogo/l01080193-unidades-administrativas-de-la-ciudad-de-barcelona"
_ARCHIVO = Path(__file__).with_name("recursos") / "barcelona_limites.geojson"
_BIN = 0.001
_EPS = 1e-10


def _clave(nombre):
    n = unicodedata.normalize("NFD", nombre).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", n).strip()


def _sin_articulo(nombre):
    return re.sub(r"^(el|la|els|les|l) ", "", _clave(nombre))


def _bbox(cajas):
    return tuple(op(c[i] for c in cajas) for i, op in enumerate((min, min, max, max)))


class _Anillo:
    def __init__(self, coords):
        if len(coords) < 4 or coords[0] != coords[-1]:
            raise ValueError("Anillo abierto o inválido")
        if not all(2.0 < x < 2.3 and 41.2 < y < 41.6 for x, y in coords):
            raise ValueError("Se esperaban coordenadas de Barcelona en WGS84")
        xx, yy = zip(*coords)
        self.bbox = min(yy), min(xx), max(yy), max(xx)
        self.bandas = {}
        for (x1, y1), (x2, y2) in zip(coords, coords[1:]):
            segmento = x1, y1, x2, y2
            for b in range(math.floor((min(y1, y2) - _EPS) / _BIN),
                           math.floor((max(y1, y2) + _EPS) / _BIN) + 1):
                self.bandas.setdefault(b, []).append(segmento)

    def estado(self, x, y):
        """0 afuera, 1 dentro, 2 frontera (se incluyen ambos lados compartidos)."""
        if not _en_caja(self.bbox, y, x):
            return 0
        dentro = False
        for x1, y1, x2, y2 in self.bandas.get(math.floor(y / _BIN), ()):
            if (min(x1, x2) - _EPS <= x <= max(x1, x2) + _EPS and
                min(y1, y2) - _EPS <= y <= max(y1, y2) + _EPS):
                if abs((x-x1)*(y2-y1) - (y-y1)*(x2-x1)) <= _EPS * max(abs(x2-x1), abs(y2-y1)):
                    return 2
            if (y1 > y) != (y2 > y) and x < x1 + (y-y1)*(x2-x1)/(y2-y1):
                dentro = not dentro
        return int(dentro)


def _en_caja(caja, lat, lon):
    s, o, n, e = caja
    return s - _EPS <= lat <= n + _EPS and o - _EPS <= lon <= e + _EPS


class ZonaOficial:
    def __init__(self, tipo, nombre, geometrias):
        self.tipo, self.nombre = tipo, nombre
        self.poligonos = [tuple(_Anillo(r) for r in p) for p in geometrias]
        self.bbox = _bbox([p[0].bbox for p in self.poligonos])

    def contiene(self, lat, lon):
        try:
            lat, lon = float(lat), float(lon)
        except (ValueError, TypeError, OverflowError):
            return False
        if not _en_caja(self.bbox, lat, lon):
            return False
        for exterior, *huecos in self.poligonos:
            estado = exterior.estado(lon, lat)
            if estado == 2 or (estado and not any(h.estado(lon, lat) == 1 for h in huecos)):
                return True
        return False

    def ambito(self):
        return {"tipo": self.tipo, "precision": "oficial", "nombre": self.nombre,
                "fuente": FUENTE, "url": URL}


@lru_cache(maxsize=1)
def _cargar():
    contenido = json.loads(_ARCHIVO.read_text(encoding="utf-8"))
    sets = {"distrito": {}, "barrio": {}}
    distritos = []
    for item in contenido["features"]:
        prop, g = item["properties"], item["geometry"]
        tipo, nom = prop["tipo"], prop["nombre"]
        if g["type"] not in ("Polygon", "MultiPolygon"):
            raise ValueError("Geometría administrativa inválida")
        polis = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        zona = ZonaOficial(tipo, nom, polis)
        if prop["codigo"] in sets[tipo]:
            raise ValueError("Código administrativo duplicado")
        sets[tipo][prop["codigo"]] = zona
        if tipo == "distrito":
            distritos.extend(polis)
    if set(sets["distrito"]) != {f"{i:02}" for i in range(1,11)} or set(sets["barrio"]) != {f"{i:02}" for i in range(1,74)}:
        raise ValueError("Faltan límites administrativos")
    salida = {"distrito": {}, "barrio": {}}
    for tipo, zonas in sets.items():
        for zona in zonas.values():
            salida[tipo][_sin_articulo(zona.nombre)] = zona
    salida["barrio"]["gotic"] = sets["barrio"]["02"]       # etiqueta de la app: el Gòtic
    salida["ciudad"] = ZonaOficial("ciudad", "Toda Barcelona", distritos)
    return salida


def identificador(zona):
    """Nombre de un ámbito ofrecido por la app, o None para texto libre real."""
    z = _clave(zona)
    if not z or z in ("toda barcelona", "todo barcelona"):
        return "ciudad", ""
    if z.startswith("distrito ") or z.startswith("districte ") or z.startswith("todo el distrito "):
        resto = re.sub(r"^(todo el distrito|distrito|districte) ", "", z)
        return ("distrito", _sin_articulo(resto)) if any(_sin_articulo(d) == _sin_articulo(resto) for d in barrios.DISTRITOS) else None
    b = _sin_articulo(z)
    if b == "barri gotic" or any(b == _sin_articulo(n) for ns in barrios.DISTRITOS.values() for n in ns):
        return "barrio", b
    if any(b == _sin_articulo(d) for d in barrios.DISTRITOS):
        return "distrito", b
    return None


def resolver(id):
    tipo, nombre = id
    datos = _cargar()[tipo]
    return datos if tipo == "ciudad" else datos[nombre]
