"""Canal WhatsApp (API oficial Cloud de Meta). Apagado hasta que lo configures y actives el asistente.
Seguridad: los mensajes entrantes solo se aceptan con firma válida (app secret). Respuestas siempre a mensajes del cliente."""
import hashlib
import hmac
import json
import secrets as pysecrets
import urllib.error
import urllib.request

from . import asistente, db, secretos


def http(url, body, headers, timeout=15):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=dict({"Content-Type": "application/json"}, **headers))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, {"error": e.read().decode("utf-8", "replace")[:200]}


def guardar_config(d):
    if d.get("token"):
        secretos.guardar("wa_token", str(d["token"]).strip())
    if d.get("app_secret"):
        secretos.guardar("wa_app_secret", str(d["app_secret"]).strip())
    if d.get("version"):
        db.set_setting("wa_version", str(d["version"]).strip()[:10])
    if not db.get_setting("wa_verify"):
        db.set_setting("wa_verify", pysecrets.token_urlsafe(16))


def estado():
    return {"token": secretos.existe("wa_token"), "app_secret": secretos.existe("wa_app_secret"), "verify_token": db.get_setting("wa_verify"),
            "version": db.get_setting("wa_version") or "v23.0"}


def vincular(bid, phone_id):
    phone_id = str(phone_id).strip()
    if not phone_id.isdigit():
        raise ValueError("El identificador del número de teléfono de WhatsApp son solo cifras.")
    otro = db.get_setting("wa_biz_" + phone_id)
    if otro and otro != str(bid):
        raise ValueError("Ese número ya está asignado a otro negocio.")
    db.set_setting("wa_phone_%d" % bid, phone_id)
    db.set_setting("wa_biz_" + phone_id, bid)


def configurado(bid):
    return bool(secretos.existe("wa_token") and secretos.existe("wa_app_secret") and db.get_setting("wa_phone_%d" % bid))


def firma_valida(raw, cabecera):
    sec = secretos.leer("wa_app_secret")
    if not sec:
        return False
    esperado = "sha256=" + hmac.new(sec.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, cabecera or "")


def verificar_get(qs):
    g = lambda k: (qs.get(k) or [""])[0]
    v = db.get_setting("wa_verify")
    return g("hub.challenge") if v and g("hub.mode") == "subscribe" and hmac.compare_digest(g("hub.verify_token"), v) else None


def mensajes(payload):
    for ent in payload.get("entry", []):
        for ch in ent.get("changes", []):
            val = ch.get("value", {})
            pid = (val.get("metadata") or {}).get("phone_number_id", "")
            for m in val.get("messages", []):
                yield pid, m.get("from", ""), m.get("id", ""), (m.get("text") or {}).get("body", "") if m.get("type") == "text" else ""


def enviar(phone_id, to, texto):
    tok = secretos.leer("wa_token")
    st, d = http("https://graph.facebook.com/%s/%s/messages" % (estado()["version"], phone_id),
                 {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": texto[:1500]}}, {"Authorization": "Bearer " + (tok or "")})
    if st >= 300:
        raise RuntimeError("WhatsApp respondió %s: %s" % (st, d.get("error", "")))


def procesar(payload):
    for pid, de, wamid, texto in mensajes(payload):
        bid = db.get_setting("wa_biz_" + pid)
        if not bid:
            continue
        try:
            r = asistente.responder(int(bid), texto, "whatsapp", de, ext_id=wamid)
            for t in r["respuestas"]:
                enviar(pid, de, t)
        except Exception as e:
            db.log("automatizaciones", "Error en WhatsApp", "fallida", str(e), int(bid))
