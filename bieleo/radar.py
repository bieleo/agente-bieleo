"""Radar de negocios con fuentes públicas: OpenStreetMap (Nominatim + Overpass). Gratis, sin claves.
Regla: la ausencia de un dato en OSM nunca se convierte en una afirmación (web = 'sin_comprobar')."""
import json
import math
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import date

from . import db

UA = "AgenteBieleo/0.2 (herramienta personal de prospeccion)"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
BCN_LIMITS = (41.30, 41.50, 2.05, 2.25)  # lat min/max, lon min/max
CACHE_DAYS = 7

from .sectores import OSM as ACTIVIDADES, NOMBRES, OSM_NOMBRES, CLAVES_OSM, RE_NOMBRES


class RadarError(Exception):
    pass


_last, _lk = 0.0, threading.Lock()


def http(url, data=None, timeout=30):
    """Una petición educada (máx. 1 por segundo). Los tests sustituyen esta función."""
    global _last
    with _lk:
        wait = 1.1 - (time.time() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.time()
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8")


def fetch(url, data=None):
    data = data.encode() if isinstance(data, str) else data
    key = url + "|" + (data or b"").decode()
    old = db.q("SELECT body FROM http_cache WHERE k=? AND fetched > datetime('now', ?)", (key, "-%d days" % CACHE_DAYS))
    if old:
        return old[0]["body"]
    body = http(url, data)
    if data is not None and "/api/interpreter" in url:
        try:
            if json.loads(body).get("remark"):
                return body  # un tiempo agotado de Overpass no debe quedar siete días en caché
        except (ValueError, AttributeError):
            return body
    db.ex("INSERT INTO http_cache(k,body) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET body=excluded.body, fetched=CURRENT_TIMESTAMP", (key, body))
    return body


PROVINCIA = (41.10, 42.35, 1.30, 2.85)   # lat min/max, lon min/max de la provincia de Barcelona


def geocode(zona, municipio="Barcelona"):
    """Devuelve {'bbox', 'lugar', 'area'}; 'area' es el polígono real de la zona en OSM cuando existe."""
    from . import barrios
    muni = (municipio or "Barcelona").strip() or "Barcelona"
    es_bcn = db.words(muni) == "barcelona"
    lim = BCN_LIMITS if es_bcn else PROVINCIA
    ultimo = None
    for v in (barrios.variantes(zona) if zona else [""]):
        q = ("%s, %s, España" % (v, muni)) if v else ("%s, Barcelona, España" % muni)
        url = NOMINATIM + "?" + urllib.parse.urlencode({"q": q, "format": "json", "limit": 3, "countrycodes": "es"})
        try:
            r = json.loads(fetch(url))
        except Exception as e:
            raise RadarError("No he podido consultar Nominatim (%s). Comprueba tu conexión y vuelve a intentarlo." % type(e).__name__)
        for x in r:
            lat, lon = float(x["lat"]), float(x["lon"])
            if not (lim[0] <= lat <= lim[1] and lim[2] <= lon <= lim[3]):
                ultimo = "«%s» no parece estar en %s." % (zona or muni, muni)
                continue
            s_, n_, w_, e_ = (float(t) for t in x["boundingbox"])
            area = 3600000000 + int(x["osm_id"]) if x.get("osm_type") == "relation" and x.get("osm_id") else None
            if n_ - s_ < 0.006 and not area:       # un punto o un sitio muy pequeño: ampliar a ~600 m
                s_, n_, w_, e_ = lat - 0.0055, lat + 0.0055, lon - 0.0075, lon + 0.0075
            return {"bbox": (s_, w_, n_, e_), "lugar": x.get("display_name", zona or muni), "area": area}
    raise RadarError(ultimo or "No encuentro la zona «%s» en %s. Prueba con otro nombre." % (zona or muni, muni))


MAX_OSM = 6000


class _ResultadosOSM(list):
    def __init__(self, items, parcial=False):
        super().__init__(items)
        self.parcial = parcial


def overpass(geo, tags, nombres=""):
    centro = geo.get("centro")
    if centro:
        marco = "(around:%s,%.7f,%.7f)" % (centro["radio"], centro["lat"], centro["lon"])
    else:
        marco = "(area.a)" if geo.get("area") else "(%s,%s,%s,%s)" % geo["bbox"]
    grupos = {}
    for k, v in tags:
        grupos.setdefault(k, []).append(v)
    parts = "".join('nwr["%s"~"(^|;)[[:space:]]*(%s)[[:space:]]*(;|$)"]%s;' %
                    (k, "|".join(v), marco) for k, v in grupos.items())
    if nombres:
        sin_tipo = "".join('[!"%s"]' % k for k in CLAVES_OSM)
        parts += 'nwr["name"~"%s",i]%s%s;' % (nombres, sin_tipo, marco)
    ini = "area(%d)->.a;" % geo["area"] if geo.get("area") else ""
    data = "data=" + urllib.parse.quote("[out:json][timeout:25];%s(%s);out center tags %d;" % (ini, parts, MAX_OSM))
    errs = []
    for url in OVERPASS:
        try:
            d = json.loads(fetch(url, data))
            elementos = d["elements"]
            if not isinstance(elementos, list):
                raise ValueError
            if d.get("remark") and not elementos:
                raise TimeoutError("Respuesta sin resultados por error del servidor.")
            return _ResultadosOSM(elementos, bool(d.get("remark")) or len(elementos) >= MAX_OSM)
        except Exception as e:
            errs.append("%s: %s" % (urllib.parse.urlparse(url).hostname, type(e).__name__))
    raise RadarError("Los servidores públicos de OpenStreetMap no responden ahora (%s). Suele ser temporal: espera un minuto y reintenta." % "; ".join(errs))


def parse(elements, zona="", actividad=None):
    hoy, out, vistos = date.today().isoformat(), [], set()
    tags_act = ACTIVIDADES.get(actividad, [])
    for e in elements:
        if (e["type"], e["id"]) in vistos:
            continue
        vistos.add((e["type"], e["id"]))
        t = e.get("tags") or {}
        nombre = t.get("name") or t.get("name:ca") or t.get("name:es")
        if not nombre:
            continue
        por_etiqueta = any(v in [x.strip() for x in str(t.get(k) or "").split(";")] for k, v in tags_act)
        if actividad and not por_etiqueta:
            if (any(t.get(k) for k in CLAVES_OSM) or
                any(k in ("disused", "abandoned", "construction") or k.startswith(("disused:", "abandoned:", "construction:")) for k in t) or
                not RE_NOMBRES[actividad].search(nombre)):
                continue
        lat, lon = e.get("lat") or (e.get("center") or {}).get("lat"), e.get("lon") or (e.get("center") or {}).get("lon")
        ref = "%s/%s" % (e["type"], e["id"])
        url = "https://www.openstreetmap.org/" + ref
        web = t.get("website") or t.get("contact:website") or t.get("url") or ""
        phone = t.get("phone") or t.get("contact:phone") or t.get("contact:mobile") or ""
        email = t.get("email") or t.get("contact:email") or ""
        calle = " ".join(x for x in (t.get("addr:street"), t.get("addr:housenumber")) if x)
        addr = ", ".join(x for x in (calle, t.get("addr:postcode")) if x)
        fields = {"name": nombre, "phone": phone, "email": email, "address": addr, "web_url": web}
        out.append({
            "osm_ref": ref, "name": nombre, "phone": phone, "email": email, "address": addr, "web_url": web,
            "neighborhood": zona or t.get("addr:suburb", ""), "lat": lat, "lon": lon,
            "web_status": "encontrada" if web else "sin_comprobar",
            "web_nota": "Figura en OpenStreetMap (no se ha verificado que siga activa)." if web else
                        "OpenStreetMap no tiene web registrada. Eso NO significa que no tenga: compruébalo antes de afirmarlo.",
            "sources": {k: {"fuente": "OpenStreetMap", "url": url, "fecha": hoy} for k, v in fields.items() if v},
            "source": "OpenStreetMap %s (consultado %s)" % (ref, hoy),
            "fuente": "OpenStreetMap", "coincidencia": "categoría" if por_etiqueta else "nombre",
        })
    return out


def _refs_estables(item):
    refs = [item.get("osm_ref")] + list(item.get("refs_fuente") or [])
    return {ref for v in refs if (ref := db.referencia_estable(v))}


def mark_saved(results):
    crm = db.q("SELECT id,name,phone,osm_ref,address,lat,lon FROM businesses")
    by_ref, by_name = {}, {}
    for b in crm:
        ref, name = db.referencia_estable(b["osm_ref"]), db.norm(b["name"])
        if ref:
            by_ref.setdefault(ref, []).append(b)
        if name:
            by_name.setdefault(name, []).append(b)
    for r in results:
        exactas = {b["id"]: b for ref in _refs_estables(r) for b in by_ref.get(ref, ())}
        if exactas:
            candidatos = list(exactas.values())
            # Un identificador duplicado de una importación anterior requiere revisión.
            r["guardado"] = (candidatos[0]["id"] if len(candidatos) == 1 and
                             not db.direcciones_conflictivas(r, candidatos[0], solo_completas=True) else None)
        else:
            candidatos = [b for b in by_name.get(db.norm(r["name"]), ()) if db.misma_sucursal(r, b)]
            r["guardado"] = candidatos[0]["id"] if len(candidatos) == 1 else None
    return results


def _dist_m(a, b):
    return db.distancia_sucursal(a, b)


def fusionar(base, *otros):
    """Deduplica sucursales con índices por referencia/nombre, no con un recorrido cuadrático."""
    out, refs_idx, nombres_idx = [], {}, {}

    def indexar(i, item):
        if item.get("solo_vivo") or item.get("sin_nombre"):
            return
        n = db.norm(item["name"])
        if n:
            nombres_idx.setdefault(n, set()).add(i)
        for ref in _refs_estables(item):
            refs_idx.setdefault(ref, set()).add(i)

    for lista in (base, *otros):
        for c in lista:
            indice = None
            if not c.get("sin_nombre"):
                exactas = {i for ref in _refs_estables(c) for i in refs_idx.get(ref, ())}
                if exactas:
                    if len(exactas) == 1:
                        i = next(iter(exactas))
                        if not db.direcciones_conflictivas(c, out[i], solo_completas=True):
                            indice = i
                else:
                    candidatas = [i for i in nombres_idx.get(db.norm(c["name"]), ()) if db.misma_sucursal(c, out[i])]
                    if len(candidatas) == 1:
                        indice = candidatas[0]
            if indice is None:
                indexar(len(out), c)
                out.append(c)
                continue
            igual = out[indice]
            if c.get("solo_vivo"):      # sus datos no se copian: solo se anota que también sale ahí
                if c["fuente"] not in igual.setdefault("tambien_en", []):
                    igual["tambien_en"].append(c["fuente"])
                continue
            refs_fuente = _refs_estables(igual) | _refs_estables(c)
            refs_fuente.discard(db.referencia_estable(igual.get("osm_ref")))
            if refs_fuente:
                igual["refs_fuente"] = sorted(refs_fuente)
                indexar(indice, igual)
            for k in ("phone", "email", "address"):
                if not igual[k] and c[k]:
                    igual[k] = c[k]
            if not igual["web_url"] and c["web_url"]:
                igual["web_url"], igual["web_status"], igual["web_nota"] = c["web_url"], "encontrada", c["web_nota"]
            for k, v in c["sources"].items():
                igual["sources"].setdefault(k, v) if k in ("phone", "email", "web_url", "address") else igual["sources"].update({k + " (" + c["fuente"] + ")": v})
            if c["fuente"] not in igual["fuente"]:
                igual["fuente"] += " + " + c["fuente"]
    return out


EARTH_RADIUS_M = 6_371_008.8


def validar_centro(centro):
    """Centro explícito; valida antes de contactar cualquier fuente."""
    if not isinstance(centro, dict):
        raise ValueError("El centro debe contener latitud, longitud y radio.")
    try:
        values = tuple(centro[k] for k in ("lat", "lon", "radio"))
        if any(isinstance(v, bool) for v in values):
            raise ValueError
        lat, lon, radio = map(float, values)
    except (KeyError, TypeError, ValueError, OverflowError):
        raise ValueError("Selecciona un punto válido y un radio entre 100 y 5000 metros.") from None
    if not (-85 <= lat <= 85 and -180 <= lon <= 180 and 100 <= radio <= 5000):
        raise ValueError("Selecciona un punto válido y un radio entre 100 y 5000 metros.")
    return {"lat": lat, "lon": lon, "radio": radio}


def _caja_circulo(centro):
    lat, lon, radio = (centro[k] for k in ("lat", "lon", "radio"))
    delta = radio / EARTH_RADIUS_M
    dlat = math.degrees(delta)
    dlon = math.degrees(math.asin(math.sin(delta) / math.cos(math.radians(lat))))
    west, east = lon - dlon, lon + dlon
    if west < -180 or east > 180:
        # El filtro circular exacto descartará lo que quede fuera de ambos lados.
        west, east = -180, 180
    return lat - dlat, west, lat + dlat, east


def distancia_centro(lat, lon, centro):
    """Distancia geodésica aproximada en metros, o None sin coordenadas válidas."""
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError, OverflowError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    a, b = math.radians(centro["lat"]), math.radians(lat)
    dlon = math.radians(lon - centro["lon"])
    h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(min(1, max(0, h))))


def en_circulo(items, centro):
    out = []
    for item in items:
        d = distancia_centro(item.get("lat"), item.get("lon"), centro)
        if d is not None and d <= centro["radio"]:
            out.append((d, item))
    out.sort(key=lambda t: t[0])
    for d, item in out:
        item["distancia_m"] = round(d)
    return [item for _, item in out]


_PAGINAS = {}
_PAGINAS_LOCK = threading.Lock()
_PAGINAS_TTL = 600
_PAGINAS_MAX = 8
_MAX_FILAS_PAGINA = 200
_PRIORIDAD = {"alta": 0, "media": 1, "baja": 2, "pendiente": 3}


def _num_pagina(valor, predeterminado, maximo):
    if valor is None:
        return predeterminado
    if isinstance(valor, bool) or not re.fullmatch(r"[1-9][0-9]{0,8}", str(valor)):
        raise ValueError("Número de página o tamaño de página no válido.")
    return min(int(valor), maximo)


def _filtrar_paginas(items, filtros):
    if not isinstance(filtros, (dict, type(None))):
        raise ValueError("Filtros del radar no válidos.")
    f = filtros or {}
    texto = db.words(str(f.get("texto") or "")[:150])
    prioridad, orden = f.get("prioridad"), f.get("orden")
    if not isinstance(prioridad, str) or prioridad not in _PRIORIDAD:
        prioridad = ""
    if orden not in ("prioridad", "distancia", "tel", "nombre", ""):
        orden = ""
    incluir_sin_nombre = f.get("incluir_sin_nombre", True) is not False
    resultado = [r for r in items if
                 (incluir_sin_nombre or not r.get("sin_nombre")) and
                 (not f.get("sin_web") or r["web_status"] != "encontrada") and
                 (not f.get("con_tel") or r.get("phone")) and
                 (not texto or texto in db.words(" ".join(str(r.get(k) or "") for k in ("name", "address", "phone"))))]
    if prioridad or orden == "prioridad":
        hay_evidencia = db.q("SELECT EXISTS(SELECT 1 FROM businesses) OR "
                             "EXISTS(SELECT 1 FROM radar_revision_web WHERE revisada >= date('now','-30 days')) AS registrada")[0]["registrada"]
        if not hay_evidencia:
            return resultado if prioridad in ("", "pendiente") else []
        from . import oportunidades
        resultado = oportunidades.aplicar(mark_saved([dict(r) for r in resultado]))
        if prioridad:
            resultado = [r for r in resultado if r["oportunidad"]["nivel"] == prioridad]
        if orden == "prioridad":
            resultado.sort(key=lambda r: _PRIORIDAD.get(r["oportunidad"]["nivel"], 3))
    elif orden == "distancia":
        resultado.sort(key=lambda r: r.get("distancia_m", float("inf")))
    elif orden == "tel":
        resultado.sort(key=lambda r: not bool(r.get("phone")))
    elif orden == "nombre":
        resultado.sort(key=lambda r: db.words(r["name"]))
    return resultado


def _purgar_paginas(ahora):
    for id in tuple(_PAGINAS):
        if _PAGINAS[id][0] <= ahora:
            del _PAGINAS[id]


def _paginada(id, meta, items, pagina, por_pagina, filtros):
    from . import oportunidades
    tam = _num_pagina(por_pagina, 100, _MAX_FILAS_PAGINA)
    rows = _filtrar_paginas(items, filtros)
    paginas = max(1, (len(rows) + tam - 1) // tam)
    pagina = _num_pagina(pagina, 1, paginas)
    offset = (pagina - 1) * tam
    # Los datos de CRM/revisión se releen en cada página; el origen no se vuelve a consultar.
    res = oportunidades.aplicar(mark_saved([dict(r) for r in rows[offset:offset + tam]]))
    return dict(meta, resultados=res, paginacion={"busqueda_id": id, "pagina": pagina,
                "por_pagina": tam, "paginas": paginas, "total": len(rows),
                "tiene_anterior": pagina > 1, "tiene_siguiente": pagina < paginas})


def pagina_radar(busqueda_id, pagina=1, por_pagina=100, filtros=None):
    if not isinstance(busqueda_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,50}", busqueda_id):
        raise ValueError("La búsqueda ya no está disponible. Pulsa Buscar para actualizarla.")
    with _PAGINAS_LOCK:
        ahora = time.monotonic()
        _purgar_paginas(ahora)
        cache = _PAGINAS.pop(busqueda_id, None)
        if not cache:
            raise ValueError("La búsqueda caducó. Pulsa Buscar para actualizarla.")
        _, meta, items = cache
        _PAGINAS[busqueda_id] = (ahora + _PAGINAS_TTL, meta, items)
    return _paginada(busqueda_id, meta, items, pagina, por_pagina, filtros)


def _primera_pagina(meta, items, pagina, por_pagina, filtros):
    import secrets
    id = secrets.token_urlsafe(18)
    with _PAGINAS_LOCK:
        ahora = time.monotonic()
        _purgar_paginas(ahora)
        if len(_PAGINAS) >= _PAGINAS_MAX:
            del _PAGINAS[next(iter(_PAGINAS))]
        _PAGINAS[id] = (ahora + _PAGINAS_TTL, meta, items)
    return _paginada(id, meta, items, pagina, por_pagina, filtros)


def search(zona, actividad, fuentes=("osm", "censo"), municipio="Barcelona", centro=None,
           pagina=None, por_pagina=100, filtros=None):
    from . import censo, diba, foursquare, limites_bcn, overture, oportunidades
    from . import fuentes as fuentes_mod

    if actividad not in ACTIVIDADES:
        raise RadarError("Actividad no disponible en el radar.")
    if pagina is not None:
        _num_pagina(pagina, 1, 999999999)
        _num_pagina(por_pagina, 100, _MAX_FILAS_PAGINA)
        if not isinstance(filtros, (dict, type(None))):
            raise ValueError("Filtros del radar no válidos.")
    zona = (zona or "").strip()
    muni = (municipio or "Barcelona").strip() or "Barcelona"
    bcn = db.words(muni) == "barcelona"
    avisos, cobertura, grupos, err, lugar, geo = [], [], [], None, zona or muni, None
    oficial, fallo_limites = None, False
    ambito = {"tipo": "zona", "precision": "no_disponible", "nombre": lugar}
    if centro is not None:
        centro = validar_centro(centro)
        zona = ""
        lugar = "Alrededor del punto marcado (%g m)" % centro["radio"]
        ambito = {"tipo": "radio", "precision": "exacta", "nombre": lugar}
        geo = {"bbox": _caja_circulo(centro), "centro": centro, "area": None, "lugar": lugar}
    else:
        id_zona = limites_bcn.identificador(zona) if bcn else None
        if id_zona:
            try:
                oficial = limites_bcn.resolver(id_zona)
                lugar = oficial.nombre
                ambito = oficial.ambito()
                geo = {"bbox": oficial.bbox, "lugar": lugar, "area": None, "oficial": True}
                if id_zona[0] == "ciudad":
                    zona = ""
            except (OSError, ValueError, TypeError, KeyError) as e:
                fallo_limites = True
                ambito = {"tipo": id_zona[0], "precision": "no_disponible", "nombre": lugar}
                err = RadarError("No se pudieron cargar los límites oficiales de Barcelona (%s). "
                                 "No se ha ampliado la búsqueda. Puedes marcar un punto y usar el radio." % type(e).__name__)
        elif "osm" in fuentes or ("fsq" in fuentes and pagina is None) or ("overture" in fuentes and bcn and zona):
            try:
                geo = geocode(zona, muni)
                lugar = geo["lugar"]
                ambito = {"tipo": "zona", "precision": "aproximada", "nombre": lugar}
            except RadarError as e:
                err = e
    seleccionadas = dict.fromkeys(fuentes)
    nombre_fuente = {"osm": "OpenStreetMap", "overture": "Overture Places", "censo": "Censo BCN",
                     "diba": "Diputació BCN", "fsq": "Foursquare"}

    def registrar(id, rows=(), problema="", limite="", nombre=None):
        rows = list(rows)
        if centro:
            rows = en_circulo(rows, centro)
        elif oficial:
            filtradas = [r for r in rows if oficial.contiene(r.get("lat"), r.get("lon"))]
            if any(r.get("lat") is None or r.get("lon") is None for r in rows):
                limite = (limite + " " if limite else "") + "Se excluyeron fichas sin coordenadas que permitieran comprobar el límite."
            rows = filtradas
        nombre = nombre or nombre_fuente.get(id, id)
        grupos.append(rows)
        if problema or limite:
            avisos.append(problema or limite)
        cobertura.append({"id": id, "nombre": nombre,
                          "estado": "no_disponible" if problema else ("parcial" if limite else ("ok" if rows else "vacia")),
                          "coincidencias": len(rows), "mensaje": problema or limite})

    # Primero fuentes abiertas antes que fuentes cuyos datos solo se muestran en vivo.
    orden = [x for x in ("osm", "censo", "diba", "overture") if x in seleccionadas]
    orden += [f for f in seleccionadas if f not in nombre_fuente]
    if "fsq" in seleccionadas:
        orden.append("fsq")
    for f in orden:
        if fallo_limites:
            registrar(f, problema=str(err))
            continue
        if f == "osm":
            if not geo:
                registrar(f, problema="OpenStreetMap: %s" % (err or "no se pudo ubicar la zona."))
                continue
            try:
                crudos = overpass(geo, ACTIVIDADES[actividad], OSM_NOMBRES[actividad])
                rows = parse(crudos, oficial.nombre if oficial and oficial.tipo == "barrio" else "", actividad)
                limitado = bool(getattr(crudos, "parcial", False) or len(crudos) >= MAX_OSM)
                alcance = []
                if limitado:
                    alcance.append("OpenStreetMap devolvió una respuesta parcial o alcanzó su límite técnico; "
                                   "acota el área para ampliar la cobertura.")
                if not centro and not oficial:
                    if geo.get("area"):
                        alcance.append("OpenStreetMap usa la zona devuelta por el geocodificador, sin verificar su límite oficial.")
                    else:
                        alcance.append("OpenStreetMap usa un rectángulo aproximado sin límite administrativo; "
                                       "puede incluir zonas cercanas o municipios limítrofes.")
                registrar(f, rows, limite=" ".join(alcance))
            except RadarError as e:
                err = e
                registrar(f, problema="OpenStreetMap: %s" % e)
        elif f == "overture":
            estado = overture.estado()
            if not bcn:
                registrar(f, problema="El archivo de Overture importado cubre Barcelona ciudad.")
            elif not estado["filas"]:
                registrar(f, problema="Importa el CSV o ZIP de Overture en Oficina → Buscador.")
            elif zona and not geo:
                registrar(f, problema="Overture no pudo ubicar el barrio. La búsqueda de Toda Barcelona sigue disponible.")
            else:
                rows = overture.buscar(actividad, geo["bbox"] if geo else None,
                                       centro=centro, edicion=estado["edicion"])
                registrar(f, rows, limite="Overture: el filtro de zona usa un rectángulo aproximado." if zona and not oficial else "")
        elif f == "censo":
            if not bcn:
                registrar(f, problema="El censo del Ajuntament solo cubre la ciudad de Barcelona.")
            elif not censo.estado()["filas"]:
                registrar(f, problema="El censo de locales del Ajuntament aún no está importado.")
            else:
                rows = censo.buscar(zona, actividad)
                registrar(f, rows, limite="Censo BCN: se alcanzó el límite de 300 fichas de esa fuente." if len(rows) >= 300 else "")
        elif f == "diba":
            if not diba.estado()["filas"]:
                registrar(f, problema="El censo de la Diputació aún no está importado (pantalla del Buscador).")
            elif db.words(muni) not in {db.words(m) for m in diba.municipios()}:
                registrar(f, problema="El censo de la Diputació no incluye este municipio; solo cubre los ayuntamientos participantes.")
            else:
                rows = diba.buscar(zona, actividad, muni)
                registrar(f, rows, limite="Diputació BCN: se alcanzó el límite de 300 fichas de esa fuente." if len(rows) >= 300 else "")
        elif f == "fsq":
            if pagina is not None:
                registrar(f, problema="Foursquare se muestra solo en vivo; no se consulta ni se conserva en esta búsqueda paginada.")
            elif not geo:
                registrar(f, problema="Foursquare necesita ubicar la zona y no se ha podido.")
            else:
                try:
                    rows = foursquare.buscar(geo, actividad)
                    registrar(f, rows, limite="Foursquare solo devuelve un conjunto limitado de fichas en vivo." if rows else "")
                except RadarError as e:
                    registrar(f, problema="Foursquare: %s" % e)
        elif str(f).startswith("f:"):
            nombre = None
            try:
                fid = int(str(f)[2:])
                propia = db.q("SELECT nombre,tipo FROM fuentes WHERE id=?", (fid,))
                if propia:
                    nombre = propia[0]["nombre"]
                rows = fuentes_mod.buscar(fid, zona, actividad, limite=5000)
                limitada = bool(propia and propia[0]["tipo"] == "json") or len(rows) >= 5000
                registrar(f, rows, nombre=nombre, limite="La fuente propia devuelve un conjunto limitado de resultados." if limitada else "")
            except (RadarError, ValueError) as e:
                registrar(f, problema=str(e), nombre=nombre)
        else:
            registrar(f, problema="Fuente no reconocida.")

    if err and pagina is None and not any(x["estado"] != "no_disponible" or x["id"].startswith("f:") for x in cobertura):
        raise err  # compatibilidad con las llamadas internas anteriores al Radar paginado
    res = fusionar((), *grupos)
    if centro:
        res = en_circulo(res, centro)
    usadas = [x["nombre"] for x in cobertura if x["coincidencias"]]
    db.log("buscador", "Búsqueda: %s en %s" % (actividad, lugar if centro else zona or muni),
           detail="%d resultados (%s)" % (len(res), ", ".join(usadas) or "sin fuentes"))
    meta = {"zona": lugar, "municipio": muni, "actividad": actividad, "centro": centro, "ambito": ambito,
            "total": len(res), "cobertura": cobertura, "parcial": any(x["estado"] in ("parcial", "no_disponible") for x in cobertura),
            "avisos": avisos, "aviso": " ".join(avisos), "fuentes": usadas,
            "fuente": "OpenStreetMap (ODbL), Overture Places (licencias por fuente) y otras fuentes seleccionadas. Ninguna es completa."}
    if pagina is not None:
        return _primera_pagina(meta, res, pagina, por_pagina, filtros)
    return dict(meta, resultados=oportunidades.aplicar(mark_saved(res)))

def http_status(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=8) as r:
        return r.status


def check_web(bid):
    b = db.q("SELECT name, web_url FROM businesses WHERE id=?", (bid,))[0]
    q = urllib.parse.quote("%s Barcelona" % b["name"])
    manual = "https://duckduckgo.com/?q=" + q
    if not b["web_url"]:
        db.log("buscador", "Comprobar web", "hecha", "Sin dirección que comprobar", bid)
        return {"estado": "sin_comprobar", "mensaje": "No hay dirección guardada. Búscala a mano y, si no existe, márcalo tú como «no encontrada».", "buscar": manual}
    url = b["web_url"] if b["web_url"].startswith("http") else "http://" + b["web_url"]
    try:
        code = http_status(url)
        ok = code < 400
    except Exception as e:
        ok, code = False, type(e).__name__
    if ok:
        db.update_business(bid, {"web_status": "encontrada"})
    db.log("buscador", "Comprobar web", "hecha", "%s -> %s" % (url, code), bid)
    return {"estado": "encontrada" if ok else "sin_comprobar", "buscar": manual,
            "mensaje": "La web responde (%s)." % code if ok else "No responde (%s). Puede estar caída o bloquear la comprobación: no la doy por inexistente." % code}
