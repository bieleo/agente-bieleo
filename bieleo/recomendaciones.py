"""Una próxima acción comercial editable, a partir de las comprobaciones guardadas."""
from . import completar, db

MAX_TEXTO = 500


def sugerir(oportunidad, manual=None):
    """Genera una acción para la evidencia disponible; no crea propuestas ni contactos."""
    manual = manual or {}
    web = oportunidad.get("estado_web", "sin_revisar")
    reserva = oportunidad.get("estado_reserva", "sin_revisar")
    enlace = completar.url_publica(oportunidad.get("url_reserva"))
    proveedor = completar.proveedor(enlace) if enlace else ""
    if web == "no_localizada" and reserva == "online" and enlace:
        accion = "web_con_reserva_actual"
        destino = " de " + proveedor if proveedor else ""
        texto = "Proponer una web propia sencilla que mantenga su enlace de reservas" + destino + "."
        motivo = "No se localizó web propia en la revisión y sí se comprobó una reserva online."
    elif reserva == "solo_telefono":
        accion = "citas_online"
        texto = "Valorar una opción de citas online que conserve el teléfono y confirmar si ya usan otro canal."
        motivo = "La ficha consultada ofrece reservar por teléfono. No descarta otros canales."
    elif web == "no_localizada" and reserva == "enlace_visible":
        accion = "comprobar_reserva"
        texto = "Comprobar el enlace de citas antes de proponer una web que lo conserve."
        motivo = "No se localizó web propia y hay un enlace de reserva, pero no se ha verificado que permita reservar."
    elif web == "no_localizada":
        accion = "web_propia"
        texto = "Proponer una web propia básica y confirmar primero cómo reciben las citas."
        motivo = "No se localizó web propia en la revisión; eso no demuestra que no exista."
    elif reserva == "enlace_visible" or (reserva == "online" and not enlace):
        accion = "comprobar_reserva"
        texto = "Revisar el destino del enlace de citas antes de recomendar cambios en la agenda."
        motivo = "No hay un enlace de reserva verificado disponible en esta ficha."
    elif reserva == "no_localizada":
        accion = "buscar_reserva"
        texto = "Buscar el canal de citas en la web y en sus perfiles públicos antes de ofrecer una agenda."
        motivo = "No se encontró un enlace en la página revisada, pero puede estar en otro sitio."
    elif web == "localizada" and reserva == "online":
        accion = "sin_carencia_observada"
        texto = "No proponer cambios de web ni de agenda por ahora; conserva la comprobación."
        motivo = "Hay web propia y una opción de reserva online comprobada."
    else:
        accion = "comprobar_primero"
        texto = ("Comprobar si dispone de web propia." if reserva == "online" else
                 "Comprobar cómo se reservan las citas." if web == "localizada" else
                 "Comprobar si tiene web propia y cómo recibe citas antes de preparar una propuesta.")
        motivo = "Falta evidencia suficiente para recomendar una mejora concreta."
    ajuste = manual.get("texto") or ""
    if ajuste:
        return {"texto": ajuste, "manual": True, "editable": True, "accion": "manual",
                "motivo": "Recomendación editada por ti."}
    return {"texto": texto, "manual": False, "editable": True, "accion": accion, "motivo": motivo}


def leer(bid):
    from . import oportunidades
    r = db.q("SELECT id,web_url,osm_ref FROM businesses WHERE id=?", (bid,))
    if not r:
        raise LookupError("Negocio no encontrado.")
    b = r[0]
    item = {"osm_ref": b["osm_ref"], "web_url": b["web_url"], "guardado": b["id"]}
    return oportunidades.aplicar([item])[0]["oportunidad"]["recomendacion"]


def guardar(bid, texto):
    if not isinstance(texto, str):
        raise ValueError("La recomendación debe ser un texto.")
    texto = texto.strip()
    if len(texto) > MAX_TEXTO:
        raise ValueError("Usa como máximo %d caracteres en la recomendación." % MAX_TEXTO)
    if not db.q("SELECT 1 FROM businesses WHERE id=?", (bid,)):
        raise LookupError("Negocio no encontrado.")
    if texto:
        db.ex("INSERT INTO recomendacion_manual(business_id,texto) VALUES(?,?) "
              "ON CONFLICT(business_id) DO UPDATE SET texto=excluded.texto", (bid, texto))
    else:
        db.ex("DELETE FROM recomendacion_manual WHERE business_id=?", (bid,))
    return leer(bid)
