"""Claves y tokens protegidos. En Windows se cifran con DPAPI (solo tu usuario de Windows puede descifrarlos).
En otros sistemas se guardan codificados con permisos restringidos (menos seguro; aviso en pantalla)."""
import base64
import re
import sys

from . import db


def _path(nombre):
    if not re.fullmatch(r"[a-z0-9_]+", nombre):
        raise ValueError("Nombre de secreto no válido.")
    d = db.DATA / "secrets"
    d.mkdir(parents=True, exist_ok=True)
    return d / (nombre + ".bin")


def modo():
    return "dpapi" if sys.platform == "win32" else "base64"


def _dpapi(data, protect):
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data))
    entrada, salida = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), BLOB()
    f = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    args = (ctypes.byref(entrada), None, None, None, None, 0, ctypes.byref(salida)) if protect else \
           (ctypes.byref(entrada), None, None, None, None, 0, ctypes.byref(salida))
    if not f(*args):
        raise OSError("No se pudo %s el secreto con DPAPI." % ("proteger" if protect else "descifrar"))
    try:
        return ctypes.string_at(salida.pbData, salida.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(salida.pbData)


def guardar(nombre, texto):
    data = texto.encode("utf-8")
    blob = _dpapi(data, True) if modo() == "dpapi" else base64.b64encode(data)
    p = _path(nombre)
    p.write_bytes(modo().encode() + b":" + blob)
    try:
        p.chmod(0o600)
    except OSError:
        pass


def leer(nombre):
    p = _path(nombre)
    if not p.exists():
        return None
    m, _, blob = p.read_bytes().partition(b":")
    if m == b"dpapi":
        return _dpapi(blob, False).decode("utf-8")
    return base64.b64decode(blob).decode("utf-8")


def existe(nombre):
    return _path(nombre).exists()


def borrar(nombre):
    p = _path(nombre)
    if p.exists():
        p.unlink()
