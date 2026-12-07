"""Consola privada de ejecución explícita. Los agentes no importan este módulo."""
import http.client
import ipaddress
import json
import re
import secrets as random
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit, urlunsplit

from . import secretos


SECRETO = "privado_tokens_v1"
MAX_CARACTERES = 4000
MAX_INPUT_BYTES = 8000
MAX_TOKENS = 350
MAX_RESPONSE_BYTES = 128000
TTL_SEGUNDOS = 120
MAX_PENDIENTES = 8
_lock = threading.RLock()
_pendientes = {}


def _config():
    try:
        stored = json.loads(secretos.leer(SECRETO) or "{}")
        if isinstance(stored, dict):
            return stored
    except (OSError, ValueError, UnicodeError):
        pass
    return {}


def estado():
    c = _config()
    return {"configurada": bool(c.get("base_url") and c.get("modelo") and c.get("api_key")),
            "clave": bool(c.get("api_key")), "base_url": c.get("base_url", ""), "modelo": c.get("modelo", ""),
            "max_caracteres": MAX_CARACTERES, "max_tokens": MAX_TOKENS}


def _base(v):
    if not isinstance(v, str) or len(v) > 400:
        raise ValueError("Indica una URL base HTTPS de un proveedor externo.")
    v = v.strip()
    if re.search(r"[\\\s\x00-\x1f\x7f]", v):
        raise ValueError("La dirección del proveedor no es válida.")
    try:
        u = urlsplit(v)
        h = (u.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
        port = u.port
        if (u.scheme != "https" or not h or u.username is not None or u.password is not None or
            u.query or u.fragment or (port is not None and not 1 <= port <= 65535) or
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9.\-]*[a-z0-9])?", h) or "." not in h or
            not re.search(r"[a-z]", h.rsplit(".", 1)[-1]) or
            h.endswith((".localhost", ".local", ".internal", ".lan")) or
            any(not label or label.startswith("-") or label.endswith("-") for label in h.split("."))):
            raise ValueError
        path = u.path.rstrip("/")
        if path.endswith("/chat/completions"):
            path = path[:-len("/chat/completions")]
        return urlunsplit(("https", h + (":" + str(port) if port and port != 443 else ""), path, "", ""))
    except (ValueError, UnicodeError):
        raise ValueError("Usa una URL base HTTPS externa, sin credenciales, parámetros ni direcciones locales.") from None


def configurar(body):
    if not isinstance(body, dict) or set(body) - {"base_url", "modelo", "api_key", "borrar"}:
        raise ValueError("Configuración privada no válida.")
    with _lock:
        if body.get("borrar") is True:
            secretos.borrar(SECRETO)
            _pendientes.clear()
            return estado()
        base = _base(body.get("base_url", ""))
        bruto = body.get("modelo", "")
        if not isinstance(bruto, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,159}", bruto.strip()):
            raise ValueError("Indica el identificador de modelo del proveedor.")
        c = _config()
        key = body.get("api_key", "")
        if not isinstance(key, str):
            raise ValueError("La clave no es válida.")
        key = key.strip()
        if not key:
            # Una clave ya guardada nunca se reutiliza cuando el destino cambia.
            key = c.get("api_key", "") if c.get("base_url") == base else ""
        if not re.fullmatch(r"[!-~]{1,1200}", key):
            raise ValueError("Añade una clave válida para este destino.")
        secretos.guardar(SECRETO, json.dumps({"base_url": base, "modelo": bruto.strip(), "api_key": key}, ensure_ascii=False))
        _pendientes.clear()
        return estado()


def _purgar(now):
    for k in [k for k, v in _pendientes.items() if v["vence"] <= now]:
        del _pendientes[k]


def preparar(body):
    if not isinstance(body, dict) or set(body) != {"texto"}:
        raise ValueError("Escribe únicamente el texto que quieres enviar.")
    texto = body["texto"]
    if not isinstance(texto, str) or not texto.strip() or len(texto) > MAX_CARACTERES:
        raise ValueError("Escribe entre 1 y %d caracteres." % MAX_CARACTERES)
    try:
        size = len(texto.encode("utf-8"))
    except UnicodeError:
        raise ValueError("El texto contiene caracteres no válidos.") from None
    if size > MAX_INPUT_BYTES:
        raise ValueError("El texto ocupa demasiado. Acórtalo antes de continuar.")
    with _lock:
        c = estado()
        if not c["configurada"]:
            raise ValueError("Configura antes el proveedor privado.")
        now = time.monotonic()
        _purgar(now)
        if len(_pendientes) >= MAX_PENDIENTES:
            del _pendientes[next(iter(_pendientes))]
        id = random.token_urlsafe(32)
        _pendientes[id] = {"texto": texto, "vence": now + TTL_SEGUNDOS}
        return {"id": id, "texto": texto, "base_url": c["base_url"], "modelo": c["modelo"],
                "max_tokens": MAX_TOKENS, "vence_en_segundos": TTL_SEGUNDOS}


def _post(base, model, key, texto):
    """Una solicitud POST. TCP se conecta a una IP pública ya validada y TLS al host."""
    u = urlsplit(base)
    port = u.port or 443
    sock, conn = None, None
    try:
        infos = socket.getaddrinfo(u.hostname, port, type=socket.SOCK_STREAM)
        ips = {ipaddress.ip_address(a[4][0].split("%")[0]) for a in infos}
        if not ips or any(not ip.is_global or ip.is_multicast or
                          (getattr(ip, "ipv4_mapped", None) and not ip.ipv4_mapped.is_global) for ip in ips):
            raise ValueError("El proveedor no resuelve exclusivamente a direcciones públicas.")
        ip = min(ips, key=lambda a: (a.version, int(a)))
        sock = socket.create_connection((str(ip), port), timeout=12)
        sock = ssl.create_default_context().wrap_socket(sock, server_hostname=u.hostname)
        conn = http.client.HTTPConnection(u.hostname, port, timeout=30)
        sock.settimeout(30)
        conn.sock = sock
        request = {"model": model, "messages": [{"role": "user", "content": texto}],
                   "max_tokens": MAX_TOKENS, "stream": False}
        conn.request("POST", u.path + "/chat/completions", body=json.dumps(request, ensure_ascii=False).encode("utf-8"),
                     headers={"Authorization": "Bearer " + key, "Content-Type": "application/json", "Accept": "application/json"})
        r = conn.getresponse()
        if 300 <= r.status < 400:
            raise ValueError("El proveedor pidió redirigir la consulta. No se siguió la redirección.")
        if r.status != 200:
            raise ValueError("El proveedor respondió con error %s. No se reintentó." % r.status)
        if "application/json" not in (r.getheader("Content-Type") or "").lower():
            raise ValueError("El proveedor no devolvió JSON. No se reintentó.")
        raw = r.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("La respuesta superó el límite. No se reintentó.")
    except (OSError, http.client.HTTPException):
        raise ValueError("No se pudo completar la consulta. No se reintentó; comprueba el consumo con el proveedor antes de repetir.") from None
    finally:
        if conn:
            conn.close()
        if sock:
            sock.close()
    try:
        salida = json.loads(raw)["choices"][0]["message"]["content"]
    except (ValueError, TypeError, KeyError, IndexError, UnicodeError):
        raise ValueError("El proveedor no devolvió una respuesta de texto válida. No se reintentó.") from None
    if not isinstance(salida, str) or not salida.strip():
        raise ValueError("El proveedor no devolvió texto. No se reintentó.")
    return salida[:MAX_CARACTERES * 3]


def ejecutar(body):
    if not isinstance(body, dict) or set(body) != {"id", "confirmar"} or body.get("confirmar") is not True:
        raise ValueError("Debes confirmar explícitamente este envío de un solo uso.")
    id = body.get("id")
    if not isinstance(id, str) or len(id) > 64:
        raise ValueError("Preparación no válida.")
    with _lock:
        _purgar(time.monotonic())
        pendiente = _pendientes.pop(id, None)
        if not pendiente:
            raise ValueError("La preparación caducó o ya se usó. Prepara otra consulta.")
        c = _config()
        if not (c.get("base_url") and c.get("modelo") and c.get("api_key")):
            raise ValueError("Configura antes el proveedor privado.")
    return {"texto": _post(c["base_url"], c["modelo"], c["api_key"], pendiente["texto"])}
