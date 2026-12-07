"""Datos y contratos del encargo web. Propuestas de plantilla nunca equivalen a datos del negocio."""

import json
import re
from datetime import date

from . import completar, db

# Explicit sector catalog: a generic draft is safer than impersonating a different trade.
SECTORES = {
    "peluqueria": (r"peluquer|barber|hair", "Peluquería", "#8b2e3c", ("Corte mujer", "Corte hombre", "Tinte", "Peinado")),
    "estetica": (r"estetic|belleza|manicur|spa", "Centro de estética", "#774662", ("Cuidado facial", "Cuidado corporal", "Manicura")),
    "restaurante": (r"restaur|comida|pizzer|hosteler|gastron", "Restaurante", "#86502e", ("Carta", "Menús", "Información de mesas")),
    "cafeteria": (r"cafeter|^bar$|^bar\s", "Bar o cafetería", "#725034", ("Bebidas", "Carta", "Información del local")),
    "panaderia": (r"panader|pasteler|forn", "Panadería o pastelería", "#824d30", ("Selección de pan", "Productos de pastelería", "Pedidos")),
    "floristeria": (r"florister|flors", "Floristería", "#39604d", ("Arreglos florales", "Ramos", "Encargos")),
    "ropa": (r"ropa|moda|boutique|textil", "Tienda de ropa", "#5a4668", ("Colecciones", "Información de tallas", "Visita a tienda")),
    "gimnasio": (r"gimnas|fitness|entrenam", "Gimnasio", "#365663", ("Entrenamiento", "Actividades", "Información de inscripción")),
    "dentista": (r"dentist|dental|odontolog", "Clínica dental", "#315e68", ("Consulta inicial", "Revisión dental", "Información de citas")),
    "fisioterapia": (r"fisioter|rehabilit|fisio", "Fisioterapia", "#3b6659", ("Valoración", "Sesiones", "Información de citas")),
    "veterinario": (r"veterin", "Veterinaria", "#446342", ("Consulta veterinaria", "Cuidado preventivo", "Información de citas")),
    "taller": (r"taller|mecanic|mecanica|automotr|automat", "Taller mecánico", "#414d63", ("Mantenimiento", "Diagnóstico", "Solicitud de presupuesto")),
    "inmobiliaria": (r"inmobili|propiedad", "Inmobiliaria", "#494966", ("Venta", "Alquiler", "Información de visitas")),
}
GENERICA = ("", "Negocio local", "#3b5860", ("Información de servicios", "Consultas"))


def tipo_sector(actividad):
    palabras = db.words(actividad or "")
    return next((k for k, (patron, *_) in SECTORES.items() if re.search(patron, palabras)), "general")


def perfil_sector(actividad):
    key = tipo_sector(actividad)
    _, etiqueta, color, servicios = SECTORES.get(key, GENERICA)
    # Keep the actual sector text for generic, unfamiliar activities rather than assuming a trade.
    return key, (etiqueta if key != "general" else _linea(actividad, 65) or etiqueta), color, servicios


def _linea(t, n=180):
    return " ".join(t.split())[:n] if isinstance(t, str) else ""


def ficha_util(bid):
    """Only material previously registered for this business. A candidate is not a source."""
    try:
        d = completar.leer(bid)
    except (ValueError, TypeError):
        return {}
    if not isinstance(d, dict) or not completar.fuente_verificada(d):
        return {}
    try:
        fecha = date.fromisoformat(d["fecha"])
        if fecha > date.today():
            return {}
    except (ValueError, KeyError, TypeError):
        return {}
    return {**d, "servicios": _lineas(d.get("servicios")), "horarios": _lineas(d.get("horarios"))}


def _lineas(items):
    if not isinstance(items, list):
        return []
    return list(dict.fromkeys(l for x in items[:20] if (l := _linea(x))))


def negocio(bid):
    filas = db.q("SELECT * FROM businesses WHERE id=?", (bid,))
    if not filas:
        raise LookupError("El negocio ya no existe.")
    return filas[0]


def pendientes(b, f):
    faltan = []
    def marca(campo, accion, responsable="Tú / negocio"):
        faltan.append({"campo": campo, "responsable": responsable, "accion": accion})
    if not str(b.get("activity") or "").strip():
        marca("actividad", "Indica el sector en la ficha para sustituir la plantilla general.")
    if not str(b.get("phone") or "").strip() and not str(b.get("email") or "").strip():
        marca("contacto", "Añade un teléfono o correo público si quieres mostrarlo. No bloquea el borrador.")
    if not str(b.get("address") or "").strip():
        marca("dirección", "Comprueba la ubicación de esta sucursal antes de añadirla.")
    if not f.get("servicios"):
        marca("servicios", "Completa servicios reales del negocio con fuente y fecha; las sugerencias no son su carta.")
    marca("precios y duración", "Verifica con el negocio sus precios y tiempos. No se inventan ni se publican como hechos.")
    if not f.get("horarios"):
        marca("horario", "Confirma días y horario reales del negocio.")
    if not (f.get("estado_reserva") == "online" and str(f.get("reserva") or "").startswith("https://")):
        marca("reservas reales", "Confirma el enlace público que admite citas o elige una web sin reservas.")
    return faltan


def fuentes(b, f):
    rows = [{"campo": "identidad y dirección de la ficha", "fuente": (b.get("source") or "CRM local")[:160],
             "fecha": (b.get("created") or "")[:10], "estado": "registrado en CRM; puede faltar verificación"}]
    if f:
        for campo, existe in (("servicios", f.get("servicios")), ("horarios de cara al público", f.get("horarios")),
                             ("enlace de reserva HTTPS comprobado",
                              f.get("estado_reserva") == "online" and str(f.get("reserva") or "").startswith("https://"))):
            if existe:
                rows.append({"campo": campo, "fuente": f.get("fuente") or f.get("fuente_etiqueta") or "Datos facilitados por el negocio", "fecha": f["fecha"],
                             "estado": "verificado en Completar ficha; no consultado de nuevo"})
    return rows


def resultado_previo(bid, run_id, key):
    if not run_id:
        return {}
    rows = db.q("SELECT result FROM tasks WHERE business_id=? AND run_id=? AND key=? AND status='hecha' ORDER BY id DESC LIMIT 1",
                (bid, run_id, key))
    if not rows:
        return {}
    try:
        d = json.loads(rows[0]["result"] or "{}")
        return d if isinstance(d, dict) else {}
    except (ValueError, TypeError):
        return {}


def leer_deps(raw):
    try:
        d = json.loads(raw or "[]")
        return d if isinstance(d, list) and all(isinstance(x, str) for x in d) else []
    except (ValueError, TypeError):
        return []


def entrega(t, salida, siguientes, bloqueos=()):
    bid, run = t["business_id"], t["run_id"]
    b, f = negocio(bid), ficha_util(bid)
    previos = []
    for key in leer_deps(t.get("deps")):
        r = resultado_previo(bid, run, key)
        h = r.get("handoff") or {}
        if r:
            previos.append({"paso": key, "agente": h.get("agente") or key,
                            "artefactos": h.get("artefactos") or []})
    artefactos = []
    if t["key"] == "ficha" and salida:
        artefactos.append({"tipo": "ficha", "valor": "Ficha revisada (solo este negocio)"})
    if t["key"] == "imagenes":
        artefactos.extend({"tipo": "imagen", "valor": x.get("file"), "origen": x.get("origin")}
                          for x in salida.get("images", []) if isinstance(x, dict) and x.get("file"))
    if salida.get("version"):
        artefactos.append({"tipo": "web", "valor": "Versión %d" % salida["version"], "version": salida["version"]})
    if salida.get("checks"):
        artefactos.append({"tipo": "revisión", "valor": "%d comprobaciones" % len(salida["checks"])})
    hallazgos = salida.get("pendientes")
    pendientes_comunes = hallazgos if isinstance(hallazgos, list) else pendientes(b, f)
    proximo = ("Resolver el bloqueo indicado y pulsar Reanudar; se conserva lo ya hecho." if bloqueos
               else "Entrega a " + ", ".join(siguientes) + "." if siguientes else
               "Revisa el borrador y confirma qué datos y reservas pueden publicarse.")
    return {"business_id": bid, "run_id": run, "agente": t["agent"], "paso": t["key"], "recibe": previos,
            "fuentes": fuentes(b, f), "artefactos": artefactos,
            "pendientes": pendientes_comunes + list(bloqueos), "siguiente": proximo}


def contenido_ajeno(sector, texto):
    """High-precision sector drift signals, not a semantic certification."""
    p = db.words(texto or "")
    pistas = {
        "peluqueria": r"\b(?:peluqueria|lavacabezas|corte mujer|corte hombre|tinte capilar|peinado|peinados)\b",
        "restaurante": r"\b(?:menu degustacion|carta de vinos|reservar mesa)\b",
        "dentista": r"\b(?:implante dental|limpieza dental|revision dental)\b",
        "gimnasio": r"\b(?:sala de musculacion|entrenamiento funcional)\b",
        "taller": r"\b(?:taller mecanico|cambio de aceite|diagnostico del motor)\b",
        "veterinario": r"\b(?:consulta veterinaria|vacunacion canina)\b",
    }
    compatibles = {"estetica": {"peluqueria"}, "cafeteria": {"restaurante"}}
    return next((k for k, patron in pistas.items()
                 if k != sector and k not in compatibles.get(sector, ()) and re.search(patron, p)), "")
