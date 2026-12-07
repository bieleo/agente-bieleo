"""Fuente: Foursquare Places API (de pago tras una prueba gratuita). Reglas de uso respetadas:
 - Plan de pago por uso / sandbox: Foursquare NO permite guardar sus datos (salvo el identificador del lugar). Por eso: sin caché, nada se guarda en el CRM
   salvo lo que escribas tú o el identificador; solo se guardan datos de Foursquare si marcas que tienes un acuerdo Enterprise que lo permite.
 - Hay que citar a Foursquare como fuente (se muestra en lista y ficha).
 - Tope mensual de llamadas que fijas tú, para no gastar sin querer."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

from . import db, radar, secretos

HOST = "https://places-api.foursquare.com/places/search"
VERSION = "2025-06-17"
PAGINAS = 2           # hasta 2 llamadas (100 resultados) por búsqueda
TOPE_DEFECTO = 200
CONSULTA = {"Peluquería": "peluquería", "Centro de estética": "centro de estética", "Restaurante": "restaurante", "Bar / cafetería": "bar cafetería",
            "Gimnasio": "gimnasio", "Dentista": "dentista", "Fisioterapia": "fisioterapia", "Veterinario": "veterinario", "Panadería": "panadería",
            "Floristería": "floristería", "Tienda de ropa": "tienda de ropa", "Taller mecánico": "taller mecánico", "Inmobiliaria": "inmobiliaria"}


def http(url, headers, timeout=20):
    """Devuelve (status, dict, cabeceras). Los tests sustituyen esta función."""
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8")), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, {}, dict(e.headers)


def _mes():
    return date.today().strftime("%Y%m")


def estado():
    return {"clave": secretos.existe("foursquare"), "tope": int(db.get_setting("fsq_tope") or TOPE_DEFECTO),
            "usadas": int(db.get_setting("fsq_uso_" + _mes()) or 0), "guardar": db.get_setting("fsq_guardar") == "1"}


def guardar_config(d):
    if d.get("clave"):
        secretos.guardar("foursquare", str(d["clave"]).strip())
    if d.get("borrar_clave"):
        secretos.borrar("foursquare")
    if "tope" in d:
        db.set_setting("fsq_tope", max(0, min(100000, int(d["tope"]))))
    if "guardar" in d:
        db.set_setting("fsq_guardar", "1" if d["guardar"] else "")


def _contar():
    db.set_setting("fsq_uso_" + _mes(), estado()["usadas"] + 1)


def _llamar(url, headers):
    e = estado()
    if e["usadas"] >= e["tope"]:
        raise radar.RadarError("Has llegado al tope mensual de llamadas a Foursquare (%d). Súbelo en la pantalla del Buscador si quieres seguir; cada llamada puede costar dinero." % e["tope"])
    _contar()
    try:
        st, data, cab = http(url, headers)
    except OSError as e2:
        raise radar.RadarError("Foursquare no responde (%s). Comprueba tu conexión." % type(e2).__name__)
    if st in (401, 403):
        raise radar.RadarError("Foursquare rechaza la clave (error %d). Comprueba que es una «Service API key» válida y que tu cuenta tiene créditos." % st)
    if st == 429:
        raise radar.RadarError("Foursquare pide ir más despacio (error 429). Espera un minuto.")
    if st >= 400:
        raise radar.RadarError("Foursquare respondió con error %d." % st)
    return data, cab


def _centro_radio(bbox):
    s, w, n, e = bbox
    lat, lon = (s + n) / 2, (w + e) / 2
    r = radar._dist_m({"lat": s, "lon": w}, {"lat": n, "lon": e}) / 2
    return lat, lon, int(max(400, min(100000, r)))


def _siguiente(cab):
    link = next((v for k, v in cab.items() if k.lower() == "link"), "")
    m = re.search(r'<([^>]+)>\s*;\s*rel="?next"?', link or "")
    return m.group(1) if m else None


def buscar(geo, actividad):
    if not secretos.existe("foursquare"):
        raise radar.RadarError("Falta la clave de Foursquare (pantalla del Buscador).")
    if actividad not in CONSULTA:
        return []
    lat, lon, radio = _centro_radio(geo["bbox"])
    headers = {"Authorization": "Bearer " + secretos.leer("foursquare"), "X-Places-Api-Version": VERSION, "Accept": "application/json", "User-Agent": radar.UA}
    url = HOST + "?" + urllib.parse.urlencode({"query": CONSULTA[actividad], "ll": "%.6f,%.6f" % (lat, lon), "radius": radio, "limit": 50})
    crudos = []
    for _ in range(PAGINAS):
        data, cab = _llamar(url, headers)
        crudos += data.get("results", [])
        url = _siguiente(cab)
        if not url:
            break
    s, w, n, e = geo["bbox"]
    guardar, hoy, out = estado()["guardar"], date.today().isoformat(), []
    for p in crudos:
        la = p.get("latitude") or (p.get("geocodes", {}).get("main") or {}).get("latitude")
        lo = p.get("longitude") or (p.get("geocodes", {}).get("main") or {}).get("longitude")
        pid = p.get("fsq_place_id") or p.get("fsq_id")
        if not p.get("name") or not pid or p.get("date_closed") or la is None or lo is None or not (s <= la <= n and w <= lo <= e):
            continue
        loc = p.get("location") or {}
        dire = ", ".join(x for x in (loc.get("address"), loc.get("postcode")) if x)
        web, tel, mail = p.get("website") or "", p.get("tel") or "", p.get("email") or ""
        fuente = {"fuente": "Foursquare", "url": "https://foursquare.com", "fecha": hoy}
        out.append({"osm_ref": "fsq/" + pid, "name": p["name"], "sin_nombre": False, "phone": tel, "email": mail, "address": dire, "web_url": web, "neighborhood": loc.get("locality", ""),
                    "lat": la, "lon": lo, "web_status": "encontrada" if web else "sin_comprobar",
                    "web_nota": "Dato de Foursquare (no verificado, puede estar desactualizado)." if web else "Foursquare no trae web: no significa que no tenga. Compruébalo antes de afirmarlo.",
                    "sources": {k: fuente for k, v in (("name", 1), ("address", dire), ("phone", tel), ("email", mail), ("web_url", web)) if v}, "source": "Foursquare fsq/%s (consultado %s)" % (pid, hoy),
                    "fuente": "Foursquare", "coincidencia": "categoría", "solo_vivo": True, "restringida": not guardar,
                    "aviso_dato": "Datos de Foursquare: se muestran en vivo y %s" % ("tienes marcado que puedes guardarlos." if guardar else "no se pueden guardar en tu plan (solo su identificador).")})
    return out


def probar():
    """Una sola llamada pequeña para comprobar la clave (cuenta en el tope)."""
    if not secretos.existe("foursquare"):
        raise radar.RadarError("Falta la clave de Foursquare.")
    url = HOST + "?" + urllib.parse.urlencode({"query": "peluquería", "ll": "41.3874,2.1686", "radius": 1500, "limit": 1})
    data, _ = _llamar(url, {"Authorization": "Bearer " + secretos.leer("foursquare"), "X-Places-Api-Version": VERSION, "Accept": "application/json", "User-Agent": radar.UA})
    return "La clave funciona (%d resultado de prueba)." % len(data.get("results", []))
