"""Agente Publicidad: carteles y creatividades en SVG (se exportan a SVG o PNG desde tu navegador).
Editables antes de exportar: marca, textos, imagen y formato. La app nunca publica, envía ni gasta nada."""
import base64
import json
import mimetypes
import re
from xml.sax.saxutils import escape

from . import db, llm, sitebuilder

FORMATOS = {
    "instagram_post": ("Instagram / Facebook cuadrado (1080×1080)", 1080, 1080),
    "instagram_vertical": ("Instagram vertical 4:5 (1080×1350)", 1080, 1350),
    "story": ("Story / Reel / TikTok / estado de WhatsApp (1080×1920)", 1080, 1920),
    "facebook": ("Facebook / enlace horizontal (1200×630)", 1200, 630),
    "cartel_a4": ("Cartel A4 para imprimir (1240×1754)", 1240, 1754),
}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


# ---------- imágenes ----------
def imagenes_disponibles(bid):
    base = db.DATA / "media" / str(bid)
    if not base.exists():
        return []
    ok = (".svg", ".jpg", ".jpeg", ".png", ".webp")
    return sorted(p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file() and p.suffix.lower() in ok)


def es_ilustrativa(rel):
    return bool(rel) and not rel.startswith("authorized/")


def _data_uri(bid, rel):
    p = (db.DATA / "media" / str(bid) / rel).resolve()
    if (db.DATA / "media" / str(bid)).resolve() not in p.parents or not p.is_file():
        return ""
    mt = {".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp"}.get(p.suffix.lower(), "image/jpeg")
    return "data:%s;base64,%s" % (mt, base64.b64encode(p.read_bytes()).decode())


# ---------- datos por defecto ----------
def datos_base(bid, formato="instagram_post"):
    b = db.q("SELECT * FROM businesses WHERE id=?", (bid,))[0]
    s = sitebuilder.get_site(bid)
    c = s["content"] if s else None
    zona = b["neighborhood"] or "Barcelona"
    puntos = [servicio_texto(x) for x in sitebuilder.servicios_publicos(c)[:3]] if c else []
    cita = bool(sitebuilder.enlace_publico(bid))
    return {"formato": formato, "estilo": "foto" if c else "color",
            "marca": {"nombre": b["name"], "color": c["brand"]["primary"] if c else "#5b3cc4", "texto_color": "#ffffff"},
            "titular": "%s en %s" % (b["activity"] or "Tu negocio", zona) if not c else c["hero"]["headline"],
            "subtitulo": "Reserva online" if cita else "Conoce el negocio", "puntos": puntos, "cta": "Reservar" if cita else "Más información",
            "contacto": " · ".join(x for x in ((c["contact"]["phone"] if c else b["phone"]), (c["contact"]["address"] if c else b["address"])) if x),
            "imagen": c["hero"]["image"] if c else "",
            "aviso": c["placeholders"] if c else ""}


def _validar(bid, d):
    d = json.loads(json.dumps(d))
    if d["formato"] not in FORMATOS:
        raise ValueError("Formato desconocido.")
    if d["estilo"] not in ("foto", "color"):
        raise ValueError("Estilo desconocido.")
    for k in ("color", "texto_color"):
        if not HEX.match(d["marca"][k]):
            raise ValueError("Los colores deben ser como #8b2e3c.")
    for k, mx in (("titular", 90), ("subtitulo", 140), ("cta", 40), ("contacto", 120)):
        d[k] = str(d[k]).strip()[:mx]
    d["marca"]["nombre"] = str(d["marca"]["nombre"]).strip()[:60]
    d["puntos"] = [str(x).strip()[:60] for x in d["puntos"] if str(x).strip()][:4]
    if d["imagen"] and d["imagen"] not in imagenes_disponibles(bid):
        raise ValueError("Esa imagen no pertenece a este negocio.")
    return d


def _guardar(cid, d):
    db.ex("UPDATE creatividades SET data=?, updated=CURRENT_TIMESTAMP WHERE id=?", (json.dumps(d, ensure_ascii=False), cid))


def crear(bid, formato="instagram_post", nombre=""):
    d = _validar(bid, datos_base(bid, formato if formato in FORMATOS else "instagram_post"))
    return db.ex("INSERT INTO creatividades(business_id,tipo,nombre,data) VALUES(?,?,?,?)",
                 (bid, "cartel", (nombre or "Cartel %s" % FORMATOS[d["formato"]][0].split(" (")[0])[:60], json.dumps(d, ensure_ascii=False)))


def get(cid):
    r = db.q("SELECT * FROM creatividades WHERE id=?", (cid,))
    if not r:
        raise LookupError("Creatividad no encontrada.")
    r = r[0]
    r["data"] = json.loads(r["data"])
    return r


def actualizar(cid, cambios):
    r = get(cid)
    d = r["data"]
    for k, v in cambios.items():
        if k == "marca":
            d["marca"].update({kk: vv for kk, vv in v.items() if kk in d["marca"]})
        elif k in d and k != "aviso":
            d[k] = v
    d = _validar(r["business_id"], d)
    _guardar(cid, d)
    if "nombre" in cambios:
        db.ex("UPDATE creatividades SET nombre=? WHERE id=?", (str(cambios["nombre"])[:60], cid))
    return d


def listar(bid, tipo=None):
    rows = db.q("SELECT id,tipo,nombre,data,updated FROM creatividades WHERE business_id=?" + (" AND tipo=?" if tipo else "") + " ORDER BY id DESC", (bid, tipo) if tipo else (bid,))
    for r in rows:
        r["formato"] = json.loads(r.pop("data")).get("formato", "")
    return rows


def duplicar(cid):
    r = get(cid)
    return db.ex("INSERT INTO creatividades(business_id,tipo,nombre,data) VALUES(?,?,?,?)", (r["business_id"], r["tipo"], (r["nombre"] + " (copia)")[:60], json.dumps(r["data"], ensure_ascii=False)))


def borrar(cid):
    db.ex("DELETE FROM creatividades WHERE id=?", (cid,))


# ---------- sugerencias de texto ----------
def servicio_texto(s):
    return "%s · %g €" % (s["name"], s["price"]) if s.get("precio_confirmado") else s["name"]


def sugerir(bid):
    b = db.q("SELECT * FROM businesses WHERE id=?", (bid,))[0]
    s = sitebuilder.get_site(bid)
    zona, act = b["neighborhood"], (b["activity"] or "negocio").lower()
    cita = bool(sitebuilder.enlace_publico(bid))
    tit = [f"Tu {act} en {zona}" if zona else b["name"], "Conoce " + b["name"]]
    sub = ["Información y contacto"]
    if cita:
        tit.append("Reserva tu cita en " + b["name"])
        sub.append("Reserva online")
    c = s["content"] if s else None
    servicios = sitebuilder.servicios_publicos(c) if c else []
    precios = [x for x in servicios if x.get("precio_confirmado") and x["price"] > 0]
    if precios:
        barato = min(precios, key=lambda x: x["price"])
        tit.append("%s · %g €" % (barato["name"], barato["price"]))
    if c and (horario := sitebuilder.horario_publico(c)):
        sub.append("Horario: " + horario)
    ia, motivo = [], ""
    if llm.disponible("publicidad"):
        hechos = json.dumps({"nombre": b["name"], "actividad": b["activity"], "zona": zona,
                             "servicios": [servicio_texto(x) for x in servicios], "reserva_online_confirmada": cita}, ensure_ascii=False)

        def validar(d):
            t = [llm.sin_inventar(str(x), hechos) for x in d.get("titulares", [])][:3]
            u = [llm.sin_inventar(str(x), hechos) for x in d.get("subtitulos", [])][:3]
            if not cita and any(re.search(r"reserva|cita online|citas online", db.words(x)) for x in t + u):
                raise ValueError("no se ha confirmado una reserva online")
            if not t or any(len(x) > 60 for x in t) or any(len(x) > 90 for x in u):
                raise ValueError("titulares vacíos o demasiado largos")
            return {"titulares": t, "subtitulos": u}
        r, motivo = llm.generar_json("publicidad", "Eres redactor publicitario para negocios locales de Barcelona. Español de España, cercano y directo. Usa SOLO los datos dados: "
                                     "no inventes ofertas, descuentos, cifras, premios ni garantías. Responde SOLO con JSON: "
                                     '{"titulares":["máx 60 caracteres", "...", "..."],"subtitulos":["máx 90 caracteres","..."]}', hechos, validar)
        if r:
            ia, sub = r["titulares"], r["subtitulos"] + sub
            tit = ia + tit
    return {"titulares": tit, "subtitulos": sub, "ia": bool(ia), "motivo": motivo}


# ---------- dibujo ----------
def _envolver(texto, size, ancho):
    max_c = max(6, int(ancho / (size * 0.56)))
    lineas, act = [], ""
    for p in texto.split():
        if len(act) + len(p) + (1 if act else 0) <= max_c:
            act = (act + " " + p).strip()
        else:
            lineas.append(act)
            act = p
    return lineas + ([act] if act else [])


def _ajustar(texto, size, ancho, max_lineas, minimo):
    while True:
        l = _envolver(texto, size, ancho)
        if len(l) <= max_lineas or size <= minimo:
            if len(l) > max_lineas:
                l = l[:max_lineas]
                l[-1] = l[-1][:max(1, len(l[-1]) - 1)] + "…"
            return l, size
        size *= 0.92


def render(bid, d):
    """SVG de una creatividad (o de una escena de vídeo con la misma forma de datos)."""
    f = FORMATOS[d["formato"]]
    w, h = f[1], f[2]
    m, ancho = int(w * 0.07), w - 2 * int(w * 0.07)
    col, tcol = d["marca"]["color"], d["marca"]["texto_color"]
    e = lambda t: escape(str(t), {'"': "&quot;"})
    out = ['<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 %d %d" width="%d" height="%d" font-family="Segoe UI, Arial, sans-serif">' % (w, h, w, h),
           '<defs><linearGradient id="sh" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#000" stop-opacity=".25"/><stop offset=".45" stop-color="#000" stop-opacity=".35"/><stop offset="1" stop-color="#000" stop-opacity=".8"/></linearGradient></defs>']
    uri = _data_uri(bid, d["imagen"]) if d["estilo"] == "foto" and d["imagen"] else ""
    if uri and es_ilustrativa(d["imagen"]):    # las ilustraciones se muestran enteras, no recortadas
        top = int(m * 2.4)
        out.append('<rect width="%d" height="%d" fill="%s"/><image xlink:href="%s" x="0" y="%d" width="%d" height="%d" preserveAspectRatio="xMidYMin meet"/><rect width="%d" height="%d" fill="url(#sh)"/>' % (w, h, col, uri, top, w, h - top, w, h))
    elif uri:
        out.append('<rect width="%d" height="%d" fill="%s"/><image xlink:href="%s" x="0" y="0" width="%d" height="%d" preserveAspectRatio="xMidYMid slice"/><rect width="%d" height="%d" fill="url(#sh)"/>' % (w, h, col, uri, w, h, w, h))
    else:
        out.append('<rect width="%d" height="%d" fill="%s"/>' % (w, h, col))
    out.append('<rect x="%d" y="%d" width="%d" height="%d" rx="6" fill="%s" fill-opacity=".9"/>' % (m, m, int(w * 0.012), int(w * 0.05), tcol))
    out.append('<text x="%d" y="%d" font-size="%d" font-weight="700" fill="%s">%s</text>' % (m + int(w * 0.03), m + int(w * 0.04), int(w * 0.042), tcol, e(d["marca"]["nombre"])))
    limite = m + w * 0.07    # el bloque no puede subir más que esto (queda bajo el nombre de la marca)

    def apilar(k, puntos):
        """Apila de abajo hacia arriba: cada elemento se apoya sobre el borde superior del anterior. Devuelve (svg, y_final)."""
        partes, y = [], h - m

        def texto(lineas, size, extra, opac="1", gap=0.45):
            nonlocal y
            for ln in reversed(lineas):
                base = y - size * 0.22
                partes.append('<text x="%d" y="%d" font-size="%d" %s fill-opacity="%s">%s</text>' % (m, base, size, extra, opac, ln))
                y = base - size * 0.82
            y -= size * gap
        if d.get("contacto"):
            l, size = _ajustar(d["contacto"], w * 0.03 * k, ancho, 1, w * 0.02)
            texto([e(l[0])], size, 'fill="%s"' % tcol, ".92", 0.9)
        if d.get("cta"):
            bh, bw = w * 0.1 * k, min(ancho, max(w * 0.45 * k, len(d["cta"]) * w * 0.042 * k + w * 0.1 * k))
            y -= bh
            partes.append('<rect x="%d" y="%d" width="%d" height="%d" rx="%d" fill="%s"/>' % (m, y, bw, bh, bh / 2, tcol))
            partes.append('<text x="%d" y="%d" font-size="%d" font-weight="700" fill="%s" text-anchor="middle">%s</text>' % (m + bw / 2, y + bh * 0.64, w * 0.04 * k, col, e(d["cta"])))
            y -= w * 0.045 * k
        for pt in (reversed(d.get("puntos") or []) if puntos else []):
            l, size = _ajustar(pt, w * 0.04 * k, ancho - w * 0.05, 1, w * 0.025)
            texto(['<tspan fill-opacity=".8">•  </tspan>' + e(l[0])], size, 'fill="%s"' % tcol, "1", 0.5)
        if d.get("subtitulo"):
            l, size = _ajustar(d["subtitulo"], w * 0.048 * k, ancho, 3, w * 0.025)
            y -= w * 0.01 * k
            texto([e(x) for x in l], size, 'fill="%s"' % tcol, ".95", 0.6)
        if d.get("titular"):
            l, size = _ajustar(d["titular"], w * 0.095 * k, ancho, 4, w * 0.04)
            texto([e(x) for x in l], size, 'font-weight="800" fill="%s"' % tcol, "1", 0.2)
        return partes, y
    for k, pts in ((1, True), (0.85, True), (0.7, True), (0.7, False), (0.6, False), (0.5, False)):
        partes, y = apilar(k, pts)
        if y >= limite:
            break
    out.extend(partes)
    if uri and es_ilustrativa(d["imagen"]):
        out.append('<text x="%d" y="%d" font-size="%d" fill="%s" fill-opacity=".85" text-anchor="end">Imagen ilustrativa</text>' % (w - m, h - int(m * 0.35), int(w * 0.022), tcol))
    out.append("</svg>")
    return "".join(out)


def render_id(cid):
    r = get(cid)
    return render(r["business_id"], r["data"])
