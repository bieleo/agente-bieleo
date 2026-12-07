"""Búsqueda puntual, sin filtro de actividad y sin modificar fuentes ni CRM."""
import re
from contextlib import closing

from . import db, fuentes, google_ficha, overture, sectores

MAX_CANDIDATOS = 18


def _campo(valor, limite):
    if valor is None:
        return ""
    if not isinstance(valor, str) or len(valor) > limite:
        raise ValueError(f"Introduce texto de hasta {limite} caracteres.")
    return " ".join(valor.split())


def _nombre_coincide(consulta, nombre):
    # Palabras completas, sin distinguir acentos. Compacto solo como coincidencia
    # de nombre completo para casos como «Mc Donald» y «McDonald».
    a, b = db.words(consulta or ""), db.words(nombre or "")
    return bool(a and b and (a.replace(" ", "") == b.replace(" ", "") or set(a.split()) <= set(b.split())))


def _portal(valor):
    # Overture alterna «Carrer de Benet Mateu, 34» y «34 Carrer de Benet Mateu».
    return re.sub(r"^([0-9]{1,4}(?:[A-Za-z]|[-/][0-9]{1,4})?)\s+([^,]+)",
                  lambda m: f"{m[2]} {m[1]}", valor or "", count=1)


def _solo_via(calle):
    palabras = calle.split()
    tipo = palabras[0] if palabras[0] in db._VIAS.values() else ""
    return (tipo, " ".join(palabras[1:] if tipo else palabras))


def _coincidencia(pedido, hallado):
    a, b = _portal(pedido), _portal(hallado)
    ka, kb = db.direccion_sucursal(a), db.direccion_sucursal(b)
    if not kb:
        return "sin_direccion"
    if not ka:
        return "posible"
    (t1, v1), (t2, v2) = _solo_via(ka[0]), _solo_via(kb[0])
    # Permitir que el usuario omita «Carrer», pero no equiparar Carrer y Plaça.
    mismas_vias = ka[0] == kb[0] or ((not t1 or not t2) and v1 == v2)
    if not mismas_vias or ka[1] != kb[1]:
        return "conflicto_direccion"
    # Comparar ciudad y CP, incluso si una de las direcciones omitía el tipo de vía.
    pa, la = db._ambito_direccion(a)
    pb, lb = db._ambito_direccion(b)
    if (pa and pb and pa != pb) or (la and lb and la != lb):
        return "conflicto_direccion"
    return "exacta"


def _sectores(actividad, detalle, grupo, nombre, fuente):
    if fuente == "overture":
        # No presentar una coincidencia por nombre como categoría conocida.
        matches = [a for a in sectores.DETALLADAS
                   if sectores.tipo_overture(a, detalle, grupo, nombre) == "categoría"]
        known = matches[0] if len(matches) == 1 else ""
        if not actividad:
            return "sin_filtro", known
        if actividad in matches:
            return "coincide", known
        if not detalle or detalle in sectores.genericas(actividad):
            return "sin_clasificar", known
        return "otro", known
    known = sectores.detectar_actividad(detalle) or ""
    if not actividad:
        return "sin_filtro", known
    if not detalle:
        return "sin_clasificar", known
    if known == actividad:
        return "coincide", known
    return ("otro" if known else "sin_clasificar"), known


def _filas():
    return (
        ("crm", "CRM", """SELECT id, name nombre, address direccion, activity actividad, lat, lon
                              FROM businesses WHERE nombre_buscado(name)"""),
        ("overture", "Overture Places", """SELECT id,nombre,direccion,categoria actividad,grupo,web,telefono,lat,lon,estado,fecha,origen
                                              FROM overture_places WHERE nombre_buscado(nombre)"""),
        ("importadas", "Listas importadas", """SELECT f.id,f.nombre,f.direccion,f.actividad,s.nombre fuente
                                                    FROM fuente_filas f JOIN fuentes s ON s.id=f.fuente_id
                                                    WHERE s.tipo IN ('csv','pegar') AND nombre_buscado(f.nombre)"""),
    )


def _ambito_busqueda(zona, centro):
    """Diagnóstico adicional: no filtra la búsqueda ni pide geocodificación externa."""
    from . import limites_bcn, radar
    if centro is not None:
        c = radar.validar_centro(centro)
        def cerca(lat, lon):
            d = radar.distancia_centro(lat, lon, c)
            return d <= c["radio"] if d is not None else None
        return "radio marcado", cerca
    z = _campo(zona, 120)
    codigo = limites_bcn.identificador(z)
    if not codigo or codigo[0] == "ciudad":
        return "", None
    try:
        poligono = limites_bcn.resolver(codigo)
    except (OSError, ValueError, TypeError, KeyError):
        return "", None
    return poligono.nombre, poligono.contiene


def buscar(nombre, direccion=None, actividad=None, zona=None, centro=None):
    nombre, direccion, actividad = (_campo(nombre, 140), _campo(direccion, 220), _campo(actividad, 60))
    if len(db.norm(nombre)) < 2:
        raise ValueError("Escribe al menos dos caracteres del nombre del negocio.")
    if actividad and actividad not in sectores.DETALLADAS:
        actividad = sectores.detectar_actividad(actividad) or ""
    zona_diag, contiene = _ambito_busqueda(zona, centro)
    candidatos = []
    estados = []
    with db.LOCK, closing(db._c()) as conn:
        conn.create_function("nombre_buscado", 1, lambda candidato: _nombre_coincide(nombre, candidato))
        ed = conn.execute("SELECT v FROM settings WHERE k='overture_edicion'").fetchone()
        edicion = ed["v"] if ed else ""
        tiene_overture = bool(conn.execute("SELECT 1 FROM overture_places LIMIT 1").fetchone())
        tiene_listas = bool(conn.execute("""SELECT 1 FROM fuente_filas f JOIN fuentes s ON s.id=f.fuente_id
                                             WHERE s.tipo IN ('csv','pegar') LIMIT 1""").fetchone())
        for fid, etiqueta, sql in _filas():
            if fid == "overture":
                estado = "consultada" if tiene_overture else "sin_importar"
            elif fid == "importadas":
                estado = "consultada" if tiene_listas else "sin_importar"
            else:
                estado = "consultada"
            info = {"id": fid, "nombre": etiqueta, "estado": estado, "coincidencias": 0,
                    "mensaje": ("Índice local, no verificado en directo." if estado == "consultada"
                                else "Todavía no hay datos locales importados para esta fuente.")}
            if fid == "overture":
                info["edicion"] = edicion
            estados.append(info)
            if estado != "consultada":
                continue
            for row in conn.execute(sql):
                r = dict(row)
                info["coincidencias"] += 1
                coincidencia = _coincidencia(direccion, r["direccion"])
                sector, actividad_radar = _sectores(actividad, r["actividad"], r.get("grupo"), r["nombre"], fid)
                fecha = (r.get("fecha") or "")[:10]
                ficha = {"nombre": r["nombre"], "direccion": r["direccion"] or "",
                         "actividad": r["actividad"] or (r.get("grupo") or ""), "actividad_radar": actividad_radar,
                         "fuente": r.get("fuente") or etiqueta, "fecha": fecha, "id_crm": r["id"] if fid == "crm" else None,
                         "ref": f"{fid}/{r['id']}", "coincidencia": coincidencia, "sector": sector,
                         "estado_origen": r.get("estado") or ""}
                if contiene and r.get("lat") is not None and r.get("lon") is not None:
                    ubicado = contiene(r["lat"], r["lon"])
                    if ubicado is not None:
                        ficha["ubicacion"] = "dentro" if ubicado else "fuera"
                if fid == "overture":
                    ficha.update(url_fuente=overture.URL, edicion=edicion)
                    if coincidencia == "exacta" and actividad_radar and r.get("estado") not in {"permanently_closed", "temporarily_closed"}:
                        f = {**r, "categoria": r["actividad"], "grupo": r.get("grupo") or ""}
                        ficha["item"] = fuentes._a_resultado(f, etiqueta, ficha["ref"], overture.URL, fecha)
                        ficha["item"].update(actividad=actividad_radar, coincidencia="categoría",
                                             aviso_dato=f"Edición {edicion} · {r.get('origen') or 'Overture'}. No verificado en directo.")
                candidatos.append(ficha)
    orden = {"exacta": 0, "posible": 1, "sin_direccion": 2, "conflicto_direccion": 3}
    orden_sector = {"coincide": 0, "sin_clasificar": 1, "sin_filtro": 1, "otro": 2}
    candidatos.sort(key=lambda c: (orden[c["coincidencia"]], orden_sector[c["sector"]], c["id_crm"] is None,
                                    db.norm(c["nombre"]) != db.norm(nombre), db.words(c["nombre"]), c["ref"]))
    exactas = [c for c in candidatos if c["coincidencia"] == "exacta"]
    if exactas and actividad and all(c["sector"] == "otro" for c in exactas):
        estado, mensaje = "otro_sector", "Hay coincidencias de nombre y dirección, pero las fuentes las clasifican en otro sector."
    elif exactas:
        estado, mensaje = "coincidencias_exactas", "Hay coincidencias de nombre, calle y número. Comprueba la sucursal antes de usarla."
    elif not candidatos:
        estado, mensaje = "no_indexado", "No aparece con ese nombre en las fuentes locales consultadas. Puede existir; compruébalo en el mapa público."
    elif not db.direccion_sucursal(_portal(direccion)):
        estado, mensaje = "falta_direccion", "Añade la calle y el número para distinguir sucursales."
    elif all(c["coincidencia"] == "conflicto_direccion" for c in candidatos):
        estado, mensaje = "otra_direccion", "Encontré nombres parecidos, pero ninguno en esa dirección."
    else:
        estado, mensaje = "requiere_revision", "Hay nombres parecidos sin dirección suficiente para confirmar la sucursal."
    return {"estado": estado, "mensaje": mensaje, "candidatos": candidatos[:MAX_CANDIDATOS],
            "total_candidatos": len(candidatos), "url_google": google_ficha.url_busqueda(nombre, direccion),
            "fuentes": estados, "zona_consultada": zona_diag}
