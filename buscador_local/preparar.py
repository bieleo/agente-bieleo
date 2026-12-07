"""Prepara solo un archivo nuevo de SearXNG; no cambia tu configuración existente."""
import secrets
from pathlib import Path

directory = Path(__file__).resolve().parent / "config"
directory.mkdir(exist_ok=True)
target = directory / "settings.yml"
try:
    with target.open("x", encoding="utf-8") as h:
        h.write("\n".join((
            "use_default_settings: true",
            "server:",
            '  secret_key: "' + secrets.token_hex(32) + '"',
            "  limiter: false",
            "  image_proxy: false",
            "search:",
            "  formats:",
            "    - html",
            "    - json",
            "",
        )))
except FileExistsError:
    print("Configuracion existente conservada.")
