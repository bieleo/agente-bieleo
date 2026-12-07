"""Comprobación de motores opcionales. Si no responden, las herramientas básicas siguen disponibles."""
import urllib.request

ENGINES = [
    ("Ollama", "texto", "http://127.0.0.1:11434/api/tags",
     "Instálalo desde ollama.com (gratis, local) y arranca la aplicación."),
    ("ComfyUI", "imágenes", "http://127.0.0.1:8188/system_stats",
     "Arranca ComfyUI en local (gratis; necesita una GPU razonable)."),
    ("OpenStreetMap", "radar de negocios", "https://nominatim.openstreetmap.org/status.php?format=json",
     "Revisa tu conexión a internet; si falla un rato, es del servicio público."),
]


def check_all():
    out = []
    for name, uso, url, ayuda in ENGINES:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                ok, detail = r.status == 200, "Responde correctamente."
        except Exception as e:
            ok, detail = False, "No responde en %s (%s). %s Las herramientas básicas siguen disponibles." % (url, type(e).__name__, ayuda)
        out.append({"name": name, "uso": uso, "ok": ok, "detail": detail, "opcional": name != "OpenStreetMap", "coste": "gratis" if name == "OpenStreetMap" else "gratis, local"})
    return out
