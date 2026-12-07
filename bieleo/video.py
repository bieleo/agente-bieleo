"""Agente Vídeo: guion en escenas (portada, servicios, fotos, horario, reserva) con la misma maquetación que los carteles.
La vista previa y la grabación del vídeo (MP4 o WebM, sin música) las hace tu navegador, sin instalar nada."""
import json

from . import db, publicidad, sitebuilder

FORMATOS = ("story", "instagram_vertical", "instagram_post", "facebook")
EFECTOS = ("zoom", "fade", "none")


def _escenas_base(bid):
    b = db.q("SELECT * FROM businesses WHERE id=?", (bid,))[0]
    s = sitebuilder.get_site(bid)
    if not s:
        return [{"titulo": b["name"], "texto": "Más información", "imagen": "", "duracion": 3.5, "efecto": "fade", "cta": True}]
    c = s["content"]
    serv = " · ".join(publicidad.servicio_texto(x) for x in sitebuilder.servicios_publicos(c)[:3])
    gal = c["gallery"] + [{"image": "", "caption": ""}] * 3
    horario = sitebuilder.horario_publico(c)
    cita = bool(sitebuilder.enlace_publico(bid))
    return [
        {"titulo": c["hero"]["headline"], "texto": c["hero"]["sub"], "imagen": c["hero"]["image"], "duracion": 3.5, "efecto": "zoom", "cta": False},
        {"titulo": "Servicios", "texto": serv or "Consulta los servicios", "imagen": gal[0]["image"], "duracion": 4, "efecto": "zoom", "cta": False},
        {"titulo": gal[1]["caption"] or "Conoce el negocio", "texto": "", "imagen": gal[1]["image"], "duracion": 3, "efecto": "zoom", "cta": False},
        {"titulo": "Horario" if horario else "Información", "texto": horario, "imagen": gal[2]["image"], "duracion": 3, "efecto": "fade", "cta": False},
        {"titulo": "Reserva tu cita" if cita else "Más información", "texto": "Reserva online" if cita else "", "imagen": "", "duracion": 3.5, "efecto": "fade", "cta": True},
    ]


def crear(bid, formato="story", nombre=""):
    base = publicidad.datos_base(bid, formato if formato in FORMATOS else "story")
    p = {"formato": base["formato"], "marca": base["marca"], "contacto": base["contacto"], "escenas": _escenas_base(bid), "aviso": base["aviso"]}
    return db.ex("INSERT INTO creatividades(business_id,tipo,nombre,data) VALUES(?,?,?,?)", (bid, "video", (nombre or "Vídeo corto")[:60], json.dumps(_validar(bid, p), ensure_ascii=False)))


def _validar(bid, p):
    p = json.loads(json.dumps(p))
    if p["formato"] not in FORMATOS:
        raise ValueError("Formato de vídeo desconocido.")
    for k in ("color", "texto_color"):
        if not publicidad.HEX.match(p["marca"][k]):
            raise ValueError("Los colores deben ser como #8b2e3c.")
    p["marca"]["nombre"] = str(p["marca"]["nombre"]).strip()[:60]
    p["contacto"] = str(p["contacto"]).strip()[:120]
    esc = []
    for e in p["escenas"][:8]:
        d = float(e.get("duracion", 3))
        if not 2 <= d <= 8:
            raise ValueError("Cada escena debe durar entre 2 y 8 segundos.")
        if e.get("efecto", "zoom") not in EFECTOS:
            raise ValueError("Efecto desconocido.")
        if e.get("imagen") and e["imagen"] not in publicidad.imagenes_disponibles(bid):
            raise ValueError("Esa imagen no pertenece a este negocio.")
        esc.append({"titulo": str(e.get("titulo", "")).strip()[:80], "texto": str(e.get("texto", "")).strip()[:160], "imagen": e.get("imagen", ""),
                    "duracion": d, "efecto": e.get("efecto", "zoom"), "cta": bool(e.get("cta"))})
    if not esc:
        raise ValueError("El vídeo necesita al menos una escena.")
    p["escenas"] = esc
    return p


def get(vid):
    r = publicidad.get(vid)
    if r["tipo"] != "video":
        raise LookupError("Esto no es un vídeo.")
    return r


def actualizar(vid, cambios):
    r = get(vid)
    p = r["data"]
    for k, v in cambios.items():
        if k == "marca":
            p["marca"].update({kk: vv for kk, vv in v.items() if kk in p["marca"]})
        elif k in ("formato", "contacto", "escenas"):
            p[k] = v
    p = _validar(r["business_id"], p)
    db.ex("UPDATE creatividades SET data=?, updated=CURRENT_TIMESTAMP WHERE id=?", (json.dumps(p, ensure_ascii=False), vid))
    if "nombre" in cambios:
        db.ex("UPDATE creatividades SET nombre=? WHERE id=?", (str(cambios["nombre"])[:60], vid))
    return p


def escena_svg(vid, i):
    r = get(vid)
    p, e = r["data"], r["data"]["escenas"][i]
    d = {"formato": p["formato"], "estilo": "foto" if e["imagen"] else "color", "marca": p["marca"], "titular": e["titulo"], "subtitulo": e["texto"], "puntos": [],
         "cta": "Reserva tu cita" if e["cta"] else "", "contacto": p["contacto"] if e["cta"] else "", "imagen": e["imagen"]}
    return publicidad.render(r["business_id"], d)


def info(vid):
    r = get(vid)
    p = r["data"]
    f = publicidad.FORMATOS[p["formato"]]
    return {"id": vid, "nombre": r["nombre"], "proyecto": p, "ancho": f[1], "alto": f[2], "total": round(sum(e["duracion"] for e in p["escenas"]), 1),
            "escenas": [{"url": "/api/creatividades/%d/escena/%d.svg" % (vid, i), "duracion": e["duracion"], "efecto": e["efecto"]} for i, e in enumerate(p["escenas"])]}
