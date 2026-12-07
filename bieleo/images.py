"""Agente Imágenes: usa fotos autorizadas del negocio; para lo que falte genera ilustraciones locales marcadas como tales."""
import base64
import html
from pathlib import Path
import shutil
import uuid

from . import db, pipeline_web

SLOTS = ["portada", "g1", "g2", "g3"]
OK_EXT = (".jpg", ".jpeg", ".png", ".webp")

BANCO_PELUQUERIA = Path(__file__).with_name("recursos") / "peluqueria-editorial.webp"
FOTOS_PELUQUERIA = ("Interior de inspiración", "Detalle de corte", "Acabado de color", "Herramientas de peluquería")


def svg_sector(sector, color, slot):
    if sector == "peluqueria":
        label, kind = HAIR[slot]
        return label, _scene(kind, label)
    label = TEMAS.get(sector, TEMAS["general"])[slot]
    return label, _sector_scene(sector, color, label, slot)


def fotos_autorizadas(bid):
    base = (db.DATA / "media" / str(bid)).resolve()
    fotos = []
    for p in (base / "authorized").glob("*"):
        try:
            if (p.suffix.lower() in OK_EXT and p.is_file() and not p.is_symlink()
                    and p.resolve().is_relative_to(base)):
                fotos.append((p.stat().st_mtime_ns, p))
        except OSError:
            continue
    return [p for _, p in sorted(fotos, reverse=True)]


HAIR = [
    ("Zona de corte: sillón y espejo", "chair"),
    ("Lavacabezas", "basin"),
    ("Tijeras y peine", "tools"),
    ("Productos capilares", "shelf"),
]
TEMAS = {
    "estetica": ("Cuidado personal", "Bienestar", "Tonos suaves", "Tiempo para ti"),
    "restaurante": ("Mesa y carta", "Menú", "Presentación de plato", "Información de mesas"),
    "cafeteria": ("Café y conversación", "Selección de bebidas", "Carta", "Visita"),
    "panaderia": ("Pan y pastelería", "Selección del día", "Panadería", "Información de encargos"),
    "floristeria": ("Arreglos florales", "Ramos", "Flores y color", "Información de encargos"),
    "ropa": ("Selección de ropa", "Combinación de colores", "Colecciones", "Información de tienda"),
    "gimnasio": ("Entrenamiento", "Preparación física", "Actividades", "Información de inscripción"),
    "dentista": ("Cuidado dental", "Salud bucodental", "Revisión", "Información de citas"),
    "fisioterapia": ("Movimiento y cuidado", "Valoración", "Ejercicio suave", "Información de citas"),
    "veterinario": ("Cuidado animal", "Mascotas", "Prevención", "Información de citas"),
    "taller": ("Herramientas de taller", "Mantenimiento", "Puesta a punto", "Información de presupuestos"),
    "inmobiliaria": ("Espacios", "Búsqueda de vivienda", "Información de inmuebles", "Planifica una visita"),
    "general": ("Presentación", "Información", "Galería", "Contacto"),
}
ICONOS = {
    "restaurante": '<circle cx="425" cy="248" r="118" fill="none" stroke="white" stroke-width="14"/><circle cx="425" cy="248" r="76" fill="none" stroke="white" stroke-width="6"/><path d="M253 138v224m-24-224v74q24 45 48 0v-74M586 139v222m0-222q51 43 0 123" stroke="white" stroke-width="12" fill="none"/>',
    "cafeteria": '<path d="M270 201h250v70q0 70-125 70t-125-70zM520 212h42q95 53-42 70M242 362h322M348 174q-35-43 1-72m75 72q-35-43 1-72" stroke="white" stroke-width="12" fill="none"/>',
    "panaderia": '<path d="M232 330q13-129 120-175t208 12q58 42 13 111t-167 94q-100 35-174-42zM330 188l45 48m0-70l51 50m9-62l47 48" stroke="white" stroke-width="12" fill="none"/>',
    "floristeria": '<path d="M400 372v-125m0 68q-90 11-128-47q95-26 128 47m0 19q88 14 130-45q-91-12-130 45" stroke="white" stroke-width="11" fill="none"/><circle cx="400" cy="211" r="28" fill="white"/><path d="M400 176q-42-125 21-70q16 13-21 70m33 26q109-56 79 5q-5 15-79-5m-6 28q75 89 9 78q-17-1-9-78m-49 13q-66 96-72 28q-6-21 72-28m-11-40q-119-18-59-54q15-9 59 54" fill="white"/>',
    "ropa": '<path d="M258 202l86-58q54 65 108 0l90 50-39 67-46-23v119H341V238l-44 25z" fill="none" stroke="white" stroke-width="13" stroke-linejoin="round"/>',
    "gimnasio": '<path d="M270 254h260" stroke="white" stroke-width="14"/><rect x="258" y="185" width="32" height="138" rx="8" fill="white"/><rect x="304" y="163" width="42" height="182" rx="8" fill="white"/><rect x="454" y="163" width="42" height="182" rx="8" fill="white"/><rect x="510" y="185" width="32" height="138" rx="8" fill="white"/>',
    "dentista": '<path d="M398 165q-123-56-113 57q3 48 50 131q25 29 43-71q16-49 34 0q18 101 43 71q48-81 54-138q10-105-111-50z" fill="none" stroke="white" stroke-width="12" stroke-linejoin="round"/>',
    "fisioterapia": '<circle cx="420" cy="140" r="36" fill="white"/><path d="M311 213l88 7 52-56m-52 56l-24 67 86 13m-86-13l-48 61m134-48l29 53" fill="none" stroke="white" stroke-width="18" stroke-linecap="round"/>',
    "veterinario": '<ellipse cx="355" cy="196" rx="27" ry="38" fill="white"/><ellipse cx="435" cy="193" rx="27" ry="38" fill="white"/><ellipse cx="302" cy="249" rx="22" ry="29" fill="white"/><ellipse cx="488" cy="245" rx="22" ry="29" fill="white"/><path d="M328 327q3-54 70-83q66 29 69 83q2 43-68 23q-72 20-71-23" fill="white"/>',
    "taller": '<path d="M518 135q27 76-32 99l-155 134q-39 20-49-25q-4-16 13-30l153-122q-12-78 66-82l-15 58z" fill="none" stroke="white" stroke-width="14" stroke-linejoin="round"/>',
    "inmobiliaria": '<path d="M247 233l152-109 149 108-35 22-113-77-113 78zM289 271v87h220v-88M380 358v-71h44v71" fill="none" stroke="white" stroke-width="12" stroke-linejoin="round"/>',
    "estetica": '<path d="M400 337q-126-21-150-153q100 10 150 153q47-145 152-152q-26 139-152 152m0 0q-115 30-150-46m150 46q114 29 150-47" fill="none" stroke="white" stroke-width="11" stroke-linecap="round"/>',
    "general": '<rect x="256" y="144" width="288" height="212" rx="30" fill="none" stroke="white" stroke-width="12"/><path d="M297 305l62-57 43 42 42-76 59 88" fill="none" stroke="white" stroke-width="9"/><circle cx="335" cy="206" r="16" fill="white"/>',
}


def _sector_scene(sector, color, label, slot):
    icono = ICONOS.get(sector, ICONOS["general"])
    angulo = (-6, 8, 0, -9)[slot]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 500" role="img" aria-label="{html.escape(label, quote=True)}">'
            f'<rect width="800" height="500" fill="{color}"/><circle cx="{520-slot*90}" cy="{230+25*slot}" r="285" fill="#ffffff1b"/>'
            f'<g transform="rotate({angulo} 400 250)">{icono}</g><rect x="68" y="414" width="{70+20*slot}" height="6" rx="3" fill="white"/>'
            '</svg>')


def _scene(kind, label):
    bg = '<rect width="800" height="500" fill="#f3ece4"/><rect y="380" width="800" height="120" fill="#d9cbbb"/>'
    shapes = {
        "chair": '<rect x="150" y="60" width="200" height="290" rx="18" fill="#e8f1f5" stroke="#7a8c99" stroke-width="8"/>'
                 '<rect x="470" y="230" width="190" height="60" rx="14" fill="#8b2e3c"/><rect x="450" y="150" width="50" height="140" rx="14" fill="#8b2e3c"/>'
                 '<rect x="556" y="290" width="20" height="70" fill="#555"/><rect x="500" y="355" width="130" height="16" rx="8" fill="#333"/>',
        "basin": '<ellipse cx="300" cy="300" rx="130" ry="46" fill="#fff" stroke="#7a8c99" stroke-width="8"/><rect x="290" y="150" width="20" height="100" fill="#999"/>'
                 '<path d="M300 150 q60 -40 90 10" stroke="#999" stroke-width="12" fill="none"/><rect x="520" y="230" width="170" height="55" rx="14" fill="#8b2e3c"/>'
                 '<rect x="510" y="150" width="45" height="135" rx="14" fill="#8b2e3c"/><rect x="590" y="285" width="20" height="75" fill="#555"/>',
        "tools": '<ellipse cx="250" cy="330" rx="40" ry="26" fill="none" stroke="#b33" stroke-width="14"/><ellipse cx="350" cy="330" rx="40" ry="26" fill="none" stroke="#b33" stroke-width="14"/>'
                 '<path d="M270 310 L470 110 M330 310 L520 150" stroke="#888" stroke-width="14"/><rect x="450" y="300" width="230" height="46" rx="8" fill="#222"/>'
                 '<path d="M465 346v26M485 346v26M505 346v26M525 346v26M545 346v26M565 346v26M585 346v26M605 346v26M625 346v26M645 346v26M665 346v26" stroke="#222" stroke-width="6"/>',
        "shelf": '<rect x="120" y="190" width="560" height="14" fill="#8a6a4a"/><rect x="120" y="340" width="560" height="14" fill="#8a6a4a"/>'
                 '<rect x="160" y="100" width="50" height="90" rx="8" fill="#c0687a"/><rect x="230" y="120" width="44" height="70" rx="8" fill="#5b8fa8"/>'
                 '<rect x="300" y="90" width="56" height="100" rx="8" fill="#d8b04a"/><rect x="460" y="110" width="50" height="80" rx="8" fill="#7aa57a"/>'
                 '<rect x="170" y="250" width="60" height="90" rx="8" fill="#5b8fa8"/><rect x="260" y="270" width="50" height="70" rx="8" fill="#c0687a"/><rect x="500" y="240" width="70" height="100" rx="8" fill="#d8b04a"/>',
        "generic": '<rect x="200" y="120" width="400" height="240" rx="20" fill="#fff" stroke="#999" stroke-width="8"/>',
    }
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 500" role="img" aria-label="%s">%s%s'
            '</svg>' % (label.replace('"', ''), bg, shapes[kind]))


def prepare(bid, run_id=None):
    b = db.q("SELECT * FROM businesses WHERE id=?", (bid,))[0]
    base = db.DATA / "media" / str(bid)
    auth = fotos_autorizadas(bid)
    sector, _, color, _ = pipeline_web.perfil_sector(b["activity"])
    base.mkdir(parents=True, exist_ok=True)
    out = []
    for i, slot in enumerate(SLOTS):
        if i < len(auth):
            out.append({"slot": slot, "file": "authorized/" + auth[i].name, "illustrative": False,
                        "credit": "Foto autorizada del negocio", "caption": "Foto del local", "origin": "autorizada"})
        else:
            if sector == "peluqueria" and BANCO_PELUQUERIA.is_file():
                nombre = "peluqueria-editorial.webp"
                if not any(img.get("file") == nombre for img in out):
                    shutil.copyfile(BANCO_PELUQUERIA, base / nombre)
                out.append({"slot": slot, "file": nombre, "tile": i, "illustrative": True,
                            "credit": "Imagen de inspiración generada con IA; no muestra el local",
                            "caption": FOTOS_PELUQUERIA[i], "origin": "muestra_editorial"})
                continue
            label, svg = svg_sector(sector, color, i)
            filename = (slot if sector == "peluqueria" else sector + "-" + slot) + ".svg"
            (base / filename).write_text(svg, encoding="utf-8")
            out.append({"slot": slot, "file": filename, "illustrative": True,
                        "credit": "Ilustración generada en local", "caption": label, "origin": "generada"})
    return {"images": out, "banco": "Fotos autorizadas primero; las imágenes de inspiración llevan un aviso. No se consultaron bancos externos."}


def save_photo(bid, filename, b64):
    ext = "." + str(filename).rsplit(".", 1)[-1].lower() if "." in str(filename) else ""
    if ext not in OK_EXT:
        raise ValueError("Formato no admitido (usa JPG, PNG o WEBP).")
    raw = base64.b64decode(b64.split(",")[-1], validate=False)
    if not raw or len(raw) > 8_000_000:
        raise ValueError("La imagen está vacía o pesa más de 8 MB.")
    d = db.DATA / "media" / str(bid) / "authorized"
    d.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex[:10] + ext
    (d / name).write_bytes(raw)
    return "authorized/" + name
