import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bieleo import ffmpeg_gratis as herramienta


class FfmpegGratis(unittest.TestCase):
    def setUp(self):
        self.temporal = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporal.cleanup)
        ra = patch.object(herramienta, "RAIZ", Path(self.temporal.name).resolve())
        ra.start()
        self.addCleanup(ra.stop)
        self.entrada, self.salida = herramienta._paths()

    def test_inventario_solo_ficheros_locales_y_estado_sin_instalar(self):
        (self.entrada / "A prueba.MP4").write_bytes(b"mp4")
        (self.entrada / "z.srt").write_bytes(b"srt de prueba")
        (self.entrada / "oculto.webm").mkdir()
        (self.entrada / "radio.m3u8").write_bytes(b"#EXTM3U")
        (self.entrada / "vacio.mp4").touch()
        with patch.object(herramienta, "_buscar_binarios", return_value=None):
            data = herramienta.estado()
        self.assertFalse(data["disponible"])
        self.assertEqual(data["videos"], ["A prueba.MP4"])
        self.assertEqual(data["subtitulos"], ["z.srt"])
        self.assertEqual(Path(data["entrada"]), self.entrada)
        self.assertEqual(Path(data["salida"]), self.salida)

    def test_bloquea_rutas_arbitrarias_tipos_y_enlaces_antes_de_invocar(self):
        for nombre in ("../otra.mp4", "..\\otra.mp4", "https://ejemplo.test/a.mp4", "clip.m3u8", "clip.mp4:otro",
                       "CON.mp4", ".oculto.mp4", "archivo\x00.mp4", "clip.mp4.", " desconocido.mp4"):
            with self.subTest(nombre=nombre), patch.object(herramienta, "_run") as run:
                with self.assertRaises(ValueError):
                    herramienta.procesar({"operacion": "vertical", "archivo": nombre})
                run.assert_not_called()
        exterior = Path(self.temporal.name) / "privado.mp4"
        exterior.write_bytes(b"no debe leerse")
        try:
            (self.entrada / "enlace.mp4").symlink_to(exterior)
        except OSError:
            self.skipTest("El sistema no permite crear enlaces simbólicos en esta prueba.")
        with patch.object(herramienta, "_run") as run:
            with self.assertRaises(ValueError):
                herramienta.procesar({"operacion": "vertical", "archivo": "enlace.mp4"})
            run.assert_not_called()

    def test_limites_srt_y_tiempos(self):
        video = self.entrada / "clip.mp4"
        video.write_bytes(b"clip de prueba")
        for texto in ("[Script Info]\nWrapStyle: 0", "1\n00:00:02,000 --> 00:00:01,000\ninválido",
                      "1\n00:00:02,000 --> 00:00:03,000\ncon NUL\0"):
            with self.subTest(texto=texto), patch.object(herramienta, "_run") as run:
                (self.entrada / "subtitulos.srt").write_text(texto, encoding="utf-8")
                with self.assertRaises(ValueError):
                    herramienta.procesar({"operacion": "subtitulos", "archivo": video.name, "subtitulos": "subtitulos.srt"})
                run.assert_not_called()
        bad = (float("inf"), "nan", "", True, {}, -1)
        for t in bad:
            with self.assertRaises(ValueError):
                herramienta._duracion(t)
        with patch.object(herramienta, "MAX_VIDEO", 5):
            self.assertEqual(herramienta.estado()["videos"], [])
            with self.assertRaises(ValueError):
                herramienta.procesar({"operacion": "vertical", "archivo": video.name})

    def test_video_real_recorte_vertical_y_pista_srt(self):
        binarios = herramienta._buscar_binarios()
        if not binarios:
            self.skipTest("FFmpeg/ffprobe no están instalados.")
        ffmpeg, ffprobe = binarios
        clip = self.entrada / "Peluquería ejemplo.mp4"
        subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=15",
                        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100", "-t", "2",
                        "-c:v", "libx264", "-threads:v", "2", "-c:a", "aac", str(clip)],
                       check=True, timeout=30)
        original = clip.read_bytes()
        (self.entrada / "español.srt").write_text("1\n00:00:00,250 --> 00:00:01,500\nSubtítulo de prueba.\n", encoding="utf-8-sig")

        def ejecutar(op, **datos):
            r = herramienta.procesar({"archivo": clip.name, "operacion": op, **datos})
            destino = Path(r["ruta"])
            self.assertEqual(destino.parent, self.salida)
            self.assertEqual(destino.name, r["archivo"])
            comprobado = subprocess.check_output([str(ffprobe), "-v", "error", "-show_entries",
                                                  "format=duration:stream=codec_name,codec_type,width,height",
                                                  "-of", "json", str(destino)], timeout=15)
            return json.loads(comprobado)

        recortado = ejecutar("recortar", inicio=".3", fin=1.65)
        self.assertAlmostEqual(float(recortado["format"]["duration"]), 1.35, delta=.15)
        self.assertTrue(any(x["codec_type"] == "audio" for x in recortado["streams"]))
        for modo in ("ajustar", "recortar"):
            vertical = ejecutar("vertical", encuadre=modo)
            self.assertEqual((vertical["streams"][0]["width"], vertical["streams"][0]["height"]), (1080, 1920))
        subtitulado = ejecutar("subtitulos", subtitulos="español.srt")
        self.assertIn({"codec_name": "mov_text", "codec_type": "subtitle"}, subtitulado["streams"])
        (self.entrada / "tarde.srt").write_text("1\n00:00:10,250 --> 00:00:11,500\nFuera del video.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "después de terminar"):
            ejecutar("subtitulos", subtitulos="tarde.srt")
        self.assertEqual(clip.read_bytes(), original)
        self.assertFalse(any(p.name.startswith(".procesando-") for p in self.salida.iterdir()))

    def test_srt_incrustado_modifica_imagen_sin_otra_pista(self):
        binarios = herramienta._buscar_binarios()
        if not binarios or not herramienta._puede_incrustar(binarios[0]):
            self.skipTest("FFmpeg/ffprobe con libass no están instalados.")
        ffmpeg, ffprobe = map(str, binarios)
        clip = self.entrada / "prueba fondo.mp4"
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=black:s=320x180:r=15",
                        "-t", "1.5", "-c:v", "libx264", "-threads:v", "2", str(clip)], check=True, timeout=30)
        srt = self.entrada / "mi subtítulo.srt"
        srt.write_text("1\n00:00:00,250 --> 00:00:01,000\nTexto visible.\n", encoding="utf-8")
        args = {"archivo": clip.name, "operacion": "subtitulos", "subtitulos": srt.name}
        pista = herramienta.procesar(args)
        visible = herramienta.procesar({**args, "modo_subtitulos": "visibles"})
        self.assertIn("incrustados", visible["mensaje"])
        meta = json.loads(subprocess.check_output([ffprobe, "-v", "error", "-show_entries", "stream=codec_type",
                                                  "-of", "json", visible["ruta"]], timeout=15))
        self.assertEqual(meta["streams"], [{"codec_type": "video"}])

        def imagen(ruta):
            return subprocess.check_output([ffmpeg, "-v", "error", "-ss", "0.5", "-i", ruta, "-map", "0:v:0",
                                            "-frames:v", "1", "-f", "md5", "-"], timeout=15)

        self.assertNotEqual(imagen(pista["ruta"]), imagen(visible["ruta"]))
        with patch.object(herramienta, "_puede_incrustar", return_value=False):
            with self.assertRaisesRegex(ValueError, "libass"):
                herramienta.procesar({**args, "modo_subtitulos": "visibles"})

    def test_lista_de_reproduccion_renombrada_no_se_interpreta(self):
        ffmpeg = herramienta._buscar_binarios()
        if not ffmpeg:
            self.skipTest("FFmpeg/ffprobe no están instalados.")
        (self.entrada / "falso.mp4").write_text("#EXTM3U\n#EXT-X-TARGETDURATION:5\nhttps://ejemplo.test/privado.ts")
        with self.assertRaises(ValueError):
            herramienta.procesar({"operacion": "vertical", "archivo": "falso.mp4"})
        self.assertEqual(list(self.salida.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
