import io
import json
import unittest
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from bieleo.openverse_gratis import ErrorOpenverse, buscar


class Respuesta(io.BytesIO):
    def __init__(self, contenido, tipo="application/json; charset=utf-8"):
        super().__init__(contenido)
        self.headers = {"Content-Type": tipo}


def respuesta(datos, tipo="application/json"):
    return Respuesta(json.dumps(datos).encode("utf-8"), tipo)


def foto(**updates):
    return {
        "title": "Café de prueba",
        "creator": "Autora de ejemplo",
        "creator_url": "https://photos.example.org/autor/",
        "foreign_landing_url": "https://photos.example.org/obra/",
        "url": "https://media.example.org/obra.jpg",
        "thumbnail": "https://media.example.org/miniatura.jpg",
        "license": "by",
        "license_version": "4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "mature": False,
        **updates,
    }


class PruebasOpenverse(unittest.TestCase):
    def test_api_unica_y_solo_metadatos_que_hacen_falta(self):
        def abrir(req, timeout):
            p = urlsplit(req.full_url)
            self.assertEqual((p.scheme, p.netloc, p.path), ("https", "api.openverse.org", "/v1/images/"))
            self.assertEqual(parse_qs(p.query)["q"], ["café & tarta"])
            self.assertEqual(parse_qs(p.query)["license"], ["cc0,pdm,by"])
            self.assertEqual(parse_qs(p.query)["mature"], ["false"])
            self.assertEqual(parse_qs(p.query)["category"], ["photograph"])
            self.assertGreater(timeout, 0)
            self.assertFalse(req.has_header("Authorization"))
            return respuesta({"results": [foto()]})

        r = buscar("  café   & tarta ", abrir=abrir)
        f, = r["resultados"]
        self.assertIn("página original", r["aviso"])
        self.assertIn("Autora de ejemplo", f["atribucion"])
        self.assertIn(f["url_licencia"], f["atribucion"])
        self.assertIn(f["url_fuente"], f["atribucion"])
        self.assertEqual(f["licencia"], "CC BY 4.0")
        self.assertNotIn("media.example.org", json.dumps(r))

    def test_licencias_indicadas_y_atribucion(self):
        cc0 = foto(license="cc0", license_url="http://creativecommons.org/publicdomain/zero/1.0/",
                   creator=None, foreign_landing_url="https://photos.example.org/cc0/")
        pdm = foto(license="pdm", license_url="http://creativecommons.org/publicdomain/mark/1.0/",
                   foreign_landing_url="https://photos.example.org/pdm/")
        by_es = foto(license_url="http://creativecommons.org/licenses/by/3.0/es/",
                     license_version="3.0", foreign_landing_url="https://photos.example.org/obra-es/")
        rechazadas = [
            foto(license="by-nc"), foto(license="by-nd"), foto(license="by-sa"), foto(creator=""),
            foto(license_url="https://creativecommons.org/licenses/by-nc/4.0/"),
            foto(license_url="https://creativecommons.org.ejemplo.org/licenses/by/4.0/"),
            foto(license_url="https://creativecommons.org/licenses/by/3.0/", license_version=["3.0"]),
            foto(license_url="https://creativecommons.org/licenses/by/2.0/", license_version="4.0"),
        ]
        r = buscar("naturaleza", abrir=lambda req, timeout: respuesta({"results": rechazadas + [cc0, pdm, by_es]}))
        self.assertEqual([x["licencia"] for x in r["resultados"]],
                         ["CC0 1.0", "Marca de dominio público 1.0", "CC BY 3.0 ES"])
        self.assertTrue(all(x["url_licencia"].startswith("https://creativecommons.org/") for x in r["resultados"]))

    def test_fuentes_y_resultados_no_fiables(self):
        rechazadas = [
            None, foto(mature=True), foto(mature=None), foto(foreign_landing_url=None),
            *[foto(foreign_landing_url=url) for url in [
                "javascript:alert(1)", "https://sus@photos.example.org/foo", "https://127.0.0.1",
                "https://0x7f.0x1/x", "https://a.local/", "https://[::1]/", "https://p.example.org:99/",
                r"https://photos.example.org\@other.example.org", "https://photos.example.org/\t",
            ]],
        ]
        aceptada = foto(creator_url="javascript:alert(1)", title="Ejemplo\u202e")
        r = buscar("flores", abrir=lambda req, timeout: respuesta({"results": rechazadas + [aceptada, aceptada]}))
        self.assertEqual(len(r["resultados"]), 1)
        self.assertEqual(r["resultados"][0]["titulo"], "Ejemplo")
        self.assertEqual(r["resultados"][0]["url_autor"], "")

    def test_validacion_no_envia_datos_inadecuados(self):
        for consulta in ["", " ", "a" * 121, None, "ana@example.org", "https://example.org"]:
            with self.subTest(consulta=consulta), self.assertRaises(ErrorOpenverse):
                buscar(consulta, abrir=lambda *a, **k: self.fail("No debe hacer una petición."))

    def test_fallos_y_limites_claros(self):
        def http_error(code):
            def fallar(req, timeout):
                raise HTTPError(req.full_url, code, "test", {}, io.BytesIO())
            return fallar

        def conexion(req, timeout):
            raise URLError("error simulado")

        for patron, abrir in [
            ("limita", http_error(429)),
            ("no está disponible", http_error(302)),
            ("No se pudo conectar", conexion),
            ("ilegible", lambda req, timeout: Respuesta(b"@@@")),
            ("formato esperado", lambda req, timeout: respuesta({}, "text/html")),
            ("demasiados datos", lambda req, timeout: Respuesta(b"0" * (512 * 1024 + 1))),
            ("lista de fotos", lambda req, timeout: respuesta({"results": {}})),
        ]:
            with self.subTest(patron=patron), self.assertRaisesRegex(ErrorOpenverse, patron):
                buscar("montañas", abrir=abrir)

    def test_maximo_8_y_sin_paginacion_ni_imagenes(self):
        todas = [foto(foreign_landing_url=f"https://photos.example.org/{i}/") for i in range(18)]
        solicitudes = []

        def abrir(req, timeout):
            solicitudes.append(req.full_url)
            return respuesta({"results": todas, "next": "https://otro.example.org/"})
        self.assertEqual(len(buscar("campo", abrir=abrir)["resultados"]), 8)
        self.assertEqual(len(solicitudes), 1)


if __name__ == "__main__":
    unittest.main()
