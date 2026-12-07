"""Procesado de vídeo sin red: solo archivos locales y operaciones cerradas."""

import json
import math
import os
import re
import stat
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
# Restrict the demuxer as well as the filename: a playlist renamed to .mp4 is not a video.
FORMATOS = {".mp4": "mov", ".mov": "mov", ".m4v": "mov", ".mkv": "matroska", ".webm": "matroska", ".avi": "avi"}
OPERACIONES = {"recortar", "vertical", "subtitulos"}
MAX_VIDEO = 1024 * 1024 * 1024
MAX_SRT = 256 * 1024
MAX_SALIDA = 300 * 1024 * 1024
MAX_DURACION = 15 * 60
MAX_ORIGEN = 4 * 60 * 60
TIEMPO_FFMPEG = 300
_CERROJO = threading.Lock()
_PROHIBIDO = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_RESERVADO = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])$", re.IGNORECASE)
_TIEMPO = r"(\d{2}):([0-5]\d):([0-5]\d),(\d{3})"
_LINEA_TIEMPO = re.compile(rf"^{_TIEMPO}[ \t]+-->[ \t]+{_TIEMPO}$", re.ASCII)


def _paths():
    try:
        # Refuse symlink/junction redirection rather than silently reading elsewhere.
        cur = RAIZ.resolve(strict=True)
        for componente in ("data", "ffmpeg"):
            cur = _carpeta(cur / componente)
        return _carpeta(cur / "entrada"), _carpeta(cur / "salida")
    except (OSError, RuntimeError) as e:
        raise ValueError("No se pueden preparar las carpetas locales de FFmpeg.") from e


def _carpeta(path):
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("Las carpetas de FFmpeg deben ser locales, no enlaces.")
    path.mkdir(exist_ok=True)
    if not path.is_dir() or path.resolve(strict=True) != path:
        raise ValueError("Las carpetas de FFmpeg deben ser locales, no enlaces.")
    return path


def _buscar_binarios():
    nombres = ("ffmpeg.exe", "ffprobe.exe") if os.name == "nt" else ("ffmpeg", "ffprobe")
    sitios = [Path(p.strip('"')) for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    if os.name == "nt":
        for variable, subcarpetas in (
            ("LOCALAPPDATA", ("Microsoft/WinGet/Links",)),
            ("ProgramFiles", ("FFmpeg/bin",)),
            ("SystemDrive", ("ffmpeg/bin",)),
        ):
            val = os.environ.get(variable)
            if val:
                if variable == "SystemDrive" and len(val) == 2 and val[1] == ":":
                    val += os.sep
                sitios.extend(Path(val) / sub for sub in subcarpetas)
    encontrados = {}
    for carpeta in sitios:
        # Do not let a relative PATH entry implicitly run an executable from this app.
        if not carpeta.is_absolute() or str(carpeta).startswith(("\\\\", "//")):
            continue
        for nombre in nombres:
            try:
                candidato = carpeta / nombre
                if nombre not in encontrados and candidato.is_file() and os.access(candidato, os.X_OK):
                    # WinGet installs command symlinks. Probe adjacent to the real binary first.
                    real = candidato.resolve(strict=True)
                    if not str(real).startswith(("\\\\", "//")):
                        encontrados[nombre] = real
                        otro = real.with_name(nombres[1] if nombre == nombres[0] else nombres[0])
                        if otro.name not in encontrados and otro.is_file() and os.access(otro, os.X_OK):
                            real_otro = otro.resolve(strict=True)
                            if not str(real_otro).startswith(("\\\\", "//")):
                                encontrados[otro.name] = real_otro
            except (OSError, RuntimeError):
                continue
        if all(n in encontrados for n in nombres):
            return tuple(encontrados[n] for n in nombres)
    return None


def _nombre(nombre, extensiones):
    if (not isinstance(nombre, str) or not 1 <= len(nombre) <= 165 or nombre.strip() != nombre
            or nombre.startswith(".") or nombre.endswith(".") or _PROHIBIDO.search(nombre)):
        raise ValueError("Elige un nombre de archivo válido de la carpeta de entrada.")
    if _RESERVADO.fullmatch(nombre.split(".", 1)[0].rstrip()) or Path(nombre).suffix.lower() not in extensiones:
        raise ValueError("El formato o nombre no es compatible con esta operación.")
    return nombre


def _archivo(carpeta, nombre, extensiones, maximo):
    p = carpeta / _nombre(nombre, extensiones)
    try:
        info = p.lstat()
        if (not stat.S_ISREG(info.st_mode) or p.resolve(strict=True) != p
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise ValueError("Solo se admiten archivos locales normales, no accesos directos.")
        if not 0 < info.st_size <= maximo:
            raise ValueError(f"El archivo está vacío o supera el límite de {maximo // 1024} KB.")
    except (OSError, RuntimeError) as e:
        raise ValueError("Ese archivo no está disponible en la carpeta de entrada.") from e
    return p


def estado():
    entrada, salida = _paths()
    binarios = _buscar_binarios()
    videos, subtitulos = [], []
    try:
        for p in entrada.iterdir():
            sufijo = p.suffix.lower()
            if sufijo not in FORMATOS and sufijo != ".srt":
                continue
            es_srt = sufijo == ".srt"
            try:
                _archivo(entrada, p.name, {".srt"} if es_srt else FORMATOS, MAX_SRT if es_srt else MAX_VIDEO)
                (subtitulos if es_srt else videos).append(p.name)
            except ValueError:
                continue
    except OSError as e:
        raise ValueError("No se puede leer la carpeta de entrada de FFmpeg.") from e
    return {
        "disponible": bool(binarios),
        "mensaje": "FFmpeg y ffprobe encontrados."
        if binarios else "No encuentro FFmpeg y ffprobe. Instálalos con la distribución oficial o WinGet, añádelos al PATH y reinicia Bieleo.",
        "entrada": str(entrada),
        "salida": str(salida),
        "videos": sorted(videos, key=str.casefold),
        "subtitulos": sorted(subtitulos, key=str.casefold),
    }


def _duracion(valor):
    if isinstance(valor, (bool, dict, list, tuple)) or valor is None:
        raise ValueError("Indica tiempos válidos en segundos, por ejemplo 12.5.")
    try:
        numero = float(valor)
    except (ValueError, TypeError, OverflowError) as e:
        raise ValueError("Indica tiempos válidos en segundos, por ejemplo 12.5.") from e
    if not math.isfinite(numero) or not 0 <= numero <= MAX_ORIGEN:
        raise ValueError("Indica tiempos válidos en segundos, por ejemplo 12.5.")
    return numero


def _srt_valido(path):
    try:
        with path.open("rb") as f:
            bytes_ = f.read(MAX_SRT + 1)
        if len(bytes_) > MAX_SRT:
            raise ValueError("El SRT supera el límite de 256 KB.")
        texto = bytes_.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except (UnicodeError, OSError) as e:
        raise ValueError("El SRT debe ser un archivo de texto UTF-8.") from e
    if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", texto):
        raise ValueError("El SRT tiene caracteres de control no admitidos.")
    bloques = re.split(r"\n[ \t]*\n(?:[ \t]*\n)*", texto.strip())
    if not 1 <= len(bloques) <= 2500:
        raise ValueError("El SRT debe tener entre 1 y 2500 subtítulos.")
    primer_inicio = float("inf")
    for bloque in bloques:
        lineas = bloque.splitlines()
        if (len(lineas) < 3 or not re.fullmatch(r"[0-9]{1,6}", lineas[0].strip())
                or any(not l.strip() or len(l) > 400 for l in lineas[2:])):
            raise ValueError("Usa un SRT con número, intervalo y texto en cada bloque.")
        marca = _LINEA_TIEMPO.fullmatch(lineas[1].strip())
        if not marca:
            raise ValueError("Los intervalos SRT deben verse así: 00:00:01,000 --> 00:00:02,000.")
        a, b = [3600 * h + 60 * m + s + ms / 1000 for h, m, s, ms in
                (tuple(map(int, marca.groups()[:4])), tuple(map(int, marca.groups()[4:])))]
        if not a < b <= MAX_DURACION:
            raise ValueError("El intervalo del subtítulo no es válido o supera 15 minutos.")
        primer_inicio = min(primer_inicio, a)
    return "\n\n".join(bloques) + "\n", primer_inicio


def _entrada(path, formato):
    argumentos = ["-protocol_whitelist", "file", "-f", formato]
    if formato == "mov":
        argumentos += ["-enable_drefs", "0", "-use_absolute_path", "0"]
    return argumentos + ["-i", str(path)]


def _run(args, timeout, *, captura=False, cwd=None):
    try:
        return subprocess.run([str(x) for x in args], check=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=cwd,
                              stdout=subprocess.PIPE if captura else subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as e:
        raise ValueError("FFmpeg tardó demasiado. Prueba con un vídeo más corto.") from e
    except (OSError, subprocess.CalledProcessError) as e:
        raise ValueError("FFmpeg no pudo leer o procesar el archivo. Revisa que el vídeo sea válido y que tu FFmpeg incluya H.264.") from e


def _puede_incrustar(ffmpeg):
    salida = _run([ffmpeg, "-hide_banner", "-filters"], 10, captura=True)
    return bool(re.search(rb"^[ \t]*[A-Z.]{3}[ \t]+subtitles[ \t]+", salida.stdout, re.M))


def _duracion_video(binario, path, formato):
    resultado = _run([binario, "-v", "error", "-select_streams", "V:0", "-show_entries",
                      "format=duration:stream=width,height,duration", "-of", "json", *_entrada(path, formato)],
                     15, captura=True)
    try:
        meta = json.loads(resultado.stdout)
        video = meta["streams"][0]
        if not (0 < int(video["width"]) <= 4096 and 0 < int(video["height"]) <= 4096):
            raise ValueError
        duracion = _duracion(meta.get("format", {}).get("duration") or video.get("duration"))
        if duracion <= 0:
            raise ValueError
    except (ValueError, IndexError, KeyError, TypeError, OverflowError) as e:
        raise ValueError("Se necesita un vídeo de hasta 4096 × 4096, duración conocida y menos de 4 horas.") from e
    return duracion


def _nombre_salida(path, op):
    seguro = re.sub(r"[^\w-]+", "-", path.stem, flags=re.UNICODE).strip("-_")[:45] or "video"
    return f"{seguro}-{op}-{uuid.uuid4().hex[:12]}.mp4"


def procesar(body):
    if not isinstance(body, dict):
        raise ValueError("Elige un archivo y una operación.")
    op = body.get("operacion")
    if not isinstance(op, str) or op not in OPERACIONES:
        raise ValueError("Elige recortar, vertical o subtítulos.")
    entrada, salida = _paths()
    archivo = _archivo(entrada, body.get("archivo"), FORMATOS, MAX_VIDEO)
    formato = FORMATOS[archivo.suffix.lower()]
    srt = None
    primer_subtitulo = None
    visibles = False
    if op == "subtitulos":
        modo = body.get("modo_subtitulos", "pista")
        if modo not in ("pista", "visibles"):
            raise ValueError("Elige subtítulos visibles o pista activable.")
        visibles = modo == "visibles"
        srt, primer_subtitulo = _srt_valido(_archivo(entrada, body.get("subtitulos"), {".srt"}, MAX_SRT))
    filtro = "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    if op == "vertical":
        encuadre = body.get("encuadre", "ajustar")
        if encuadre == "ajustar":
            filtro = "scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1"
        elif encuadre == "recortar":
            filtro = "scale=1080:1920:force_original_aspect_ratio=increase:force_divisible_by=2,crop=1080:1920,setsar=1"
        else:
            raise ValueError("Elige ajustar (mantiene todo el plano) o recortar (centra el plano).")
    binarios = _buscar_binarios()
    if not binarios:
        raise ValueError("No encuentro FFmpeg y ffprobe en el PATH de este equipo.")
    if not _CERROJO.acquire(blocking=False):
        raise ValueError("Ya se está procesando un vídeo. Espera a que termine.")
    try:
        ffmpeg, ffprobe = binarios
        if visibles and not _puede_incrustar(ffmpeg):
            raise ValueError("Este FFmpeg no incluye el filtro de subtítulos (libass). Usa Pista activable o instala una versión que lo incluya.")
        total = _duracion_video(ffprobe, archivo, formato)
        if primer_subtitulo is not None and primer_subtitulo >= total:
            raise ValueError("Todos los subtítulos empiezan después de terminar el vídeo.")
        inicio = 0.0
        duracion = total
        if op == "recortar":
            inicio, fin = _duracion(body.get("inicio")), _duracion(body.get("fin"))
            if not inicio < fin <= total + 0.04 or fin - inicio < 0.1:
                raise ValueError("El fin tiene que estar después del inicio y dentro del vídeo (mínimo 0.1 segundos).")
            duracion = min(fin, total) - inicio
        if duracion > MAX_DURACION:
            raise ValueError("El resultado puede durar hasta 15 minutos. Recorta primero el vídeo.")
        nombre = _nombre_salida(archivo, op)
        destino = salida / nombre
        try:
            with tempfile.TemporaryDirectory(prefix=".procesando-", dir=salida) as trabajo:
                trabajo = Path(trabajo)
                temporal = trabajo / "video.mp4"
                # Read only one video and optional audio. Exclude attachments, chapters and unrelated metadata.
                cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-n", "-filter_threads", "2"]
                if inicio:
                    cmd += ["-ss", f"{inicio:.3f}"]
                cmd += _entrada(archivo, formato)
                if srt is not None:
                    copia = trabajo / "subtitulos.srt"
                    copia.write_text(srt, encoding="utf-8", newline="\n")
                    if visibles:
                        # Fixed ASCII relative name in the isolated work dir: no filter escaping or user paths.
                        filtro += ",subtitles=filename=subtitulos.srt"
                    else:
                        cmd += _entrada(copia, "srt")
                cmd += ["-map", "0:V:0", "-map", "0:a:0?", "-map_metadata", "-1", "-map_chapters", "-1",
                        "-vf", filtro, "-c:v", "libx264", "-threads:v", "2", "-preset", "veryfast",
                        "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
                        "-movflags", "+faststart", "-fs", str(MAX_SALIDA), "-t", f"{duracion:.3f}"]
                if srt is not None and not visibles:
                    cmd += ["-map", "1:s:0", "-c:s", "mov_text", "-disposition:s:0", "default"]
                _run(cmd + [temporal], TIEMPO_FFMPEG, cwd=trabajo)
                if not temporal.is_file() or temporal.stat().st_size <= 0:
                    raise ValueError("FFmpeg no creó ningún vídeo.")
                duracion_real = _duracion_video(ffprobe, temporal, "mov")
                if temporal.stat().st_size >= MAX_SALIDA - 2 * 1024 * 1024 or duracion_real + max(.15, duracion * .01) < duracion:
                    raise ValueError("El resultado quedó incompleto o demasiado grande. Prueba con un vídeo más corto.")
                os.replace(temporal, destino)
        except OSError as e:
            raise ValueError("No se pudo guardar el vídeo en la carpeta de salida.") from e
    finally:
        _CERROJO.release()
    mensaje = "MP4 guardado. No se modificó el archivo original."
    if op == "subtitulos":
        mensaje = ("MP4 guardado con subtítulos visibles incrustados en la imagen."
                   if visibles else "MP4 guardado con pista de subtítulos activable, no incrustada en la imagen.")
    return {"archivo": nombre, "ruta": str(destino), "mensaje": mensaje}
