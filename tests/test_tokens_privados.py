import io
import json
import socket
from unittest.mock import Mock, patch

from bieleo import db, herramientas, llm, secretos, tokens_privados as tp
from tests.test_fase3 import Base


class TestPrivado(Base):
    base = "https://api.provider.example/v1"

    def conf(self, k="clave-solo-del-dueno"):
        return tp.configurar({"base_url": self.base, "modelo": "modelo-privado", "api_key": k})

    def test_secreto_aislado_y_propietario_no_exportado(self):
        with patch.object(tp, "_post") as post:
            self.assertTrue(self.conf()["configurada"])
            preview = tp.preparar({"texto": "Texto no guardado"})
            self.assertEqual(preview["texto"], "Texto no guardado")
            post.assert_not_called()
        self.assertFalse(llm.conexiones())
        self.assertEqual(llm.get_cfg("coordinador"), {"provider": "none"})
        self.assertIn("clave-solo-del-dueno", secretos.leer(tp.SECRETO))
        self.assertNotIn("clave-solo-del-dueno", str(tp.estado()))
        import zipfile
        with zipfile.ZipFile(io.BytesIO(herramientas.copia_seguridad())) as z:
            self.assertNotIn(tp.SECRETO, " ".join(z.namelist()))
            self.assertNotIn(b"Texto no guardado", z.read("bieleo.db"))
            self.assertNotIn(b"modelo-privado", z.read("bieleo.db"))

    def test_confirmacion_exacta_y_un_envio(self):
        self.conf()
        ref = tp.preparar({"texto": "Abrir al público"})["id"]
        with patch.object(tp, "_post", return_value="respuesta") as post:
            for confirm in (False, 1, "sí", None):
                with self.assertRaises(ValueError):
                    tp.ejecutar({"id": ref, "confirmar": confirm})
            with self.assertRaises(ValueError):
                tp.ejecutar({"id": ref, "confirmar": True, "texto": "otro"})
            self.assertEqual(tp.ejecutar({"id": ref, "confirmar": True}), {"texto": "respuesta"})
            post.assert_called_once_with(self.base, "modelo-privado", "clave-solo-del-dueno", "Abrir al público")
            with self.assertRaises(ValueError):
                tp.ejecutar({"id": ref, "confirmar": True})
            self.assertEqual(post.call_count, 1)

    def test_fallo_consume_nonce_y_cambio_o_caducidad_invalida(self):
        self.conf()
        r = tp.preparar({"texto": "Consulta"})
        with patch.object(tp, "_post", side_effect=ValueError("error del proveedor")) as post:
            with self.assertRaisesRegex(ValueError, "error del proveedor"):
                tp.ejecutar({"id": r["id"], "confirmar": True})
            with self.assertRaisesRegex(ValueError, "caducó o ya se usó"):
                tp.ejecutar({"id": r["id"], "confirmar": True})
            self.assertEqual(post.call_count, 1)
        r = tp.preparar({"texto": "Consulta"})
        tp.configurar({"borrar": True})
        with patch.object(tp, "_post") as post, self.assertRaises(ValueError):
            tp.ejecutar({"id": r["id"], "confirmar": True})
        post.assert_not_called()
        self.conf()
        with patch.object(tp.time, "monotonic", side_effect=[100, 100 + tp.TTL_SEGUNDOS]):
            r = tp.preparar({"texto": "Consulta"})
            with self.assertRaisesRegex(ValueError, "caducó"):
                tp.ejecutar({"id": r["id"], "confirmar": True})

    def test_validacion_config_y_limite(self):
        self.conf()
        for url in ("http://provider.example", "https://127.0.0.1/v1", "https://foo.local/v1",
                    "https://u@provider.example", "https://provider.example/v1?x=y", "https://provider.example/v1#foo"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                tp.configurar({"base_url": url, "modelo": "q", "api_key": "test"})
        with self.assertRaisesRegex(ValueError, "clave"):
            tp.configurar({"base_url": "https://otro.example/v1", "modelo": "q"})
        with self.assertRaises(ValueError):
            tp.preparar({"texto": "a" * (tp.MAX_CARACTERES + 1)})
        with self.assertRaises(ValueError):
            tp.preparar({"texto": "📅" * 2500})
        with self.assertRaises(ValueError):
            tp.preparar({"texto": "x", "crm": "no"})

    def test_http_redireccion_no_se_sigue_publica_y_carga_limitada(self):
        response = Mock(status=307)
        conn = Mock()
        conn.getresponse.return_value = response
        ctx = Mock()
        with patch.object(tp.socket, "getaddrinfo", return_value=[(socket.AF_INET, 0, 0, "", ("8.8.8.8", 443))]), \
            patch.object(tp.socket, "create_connection") as create, patch.object(tp.ssl, "create_default_context", return_value=ctx), \
            patch.object(tp.http.client, "HTTPConnection", return_value=conn):
            with self.assertRaisesRegex(ValueError, "No se siguió"):
                tp._post(self.base, "q", "clave", "texto")
            create.assert_called_once()
            conn.request.assert_called_once()
            args, kw = conn.request.call_args
            self.assertEqual(args, ("POST", "/v1/chat/completions"))
            self.assertEqual(json.loads(kw["body"])["max_tokens"], tp.MAX_TOKENS)
            self.assertEqual(json.loads(kw["body"])["messages"], [{"role": "user", "content": "texto"}])
            self.assertEqual(kw["headers"]["Authorization"], "Bearer clave")
            response.read.assert_not_called()
        with patch.object(tp.socket, "getaddrinfo", return_value=[(socket.AF_INET, 0, 0, "", ("127.0.0.1", 443))]), \
             patch.object(tp.socket, "create_connection") as create:
            with self.assertRaisesRegex(ValueError, "públicas"):
                tp._post(self.base, "q", "clave", "texto")
            create.assert_not_called()

    def test_modelos_nube_y_ollama_local(self):
        with patch.object(llm, "http", return_value={"message": {"content": "modelo local"}}) as http:
            for m in ("qwen4:cloud", "gpt-oss:120b-cloud", "qwen4:cloud-fast"):
                llm.set_cfg("comercial", {"provider": "ollama", "model": m})
                self.assertFalse(llm.disponible("comercial"))
                with self.assertRaises(llm.LLMError):
                    llm.chat("comercial", "", "prueba")
            db.set_setting("allow_cloud", "1")
            llm.set_cfg("comercial", {"provider": "ollama", "base_url": "https://ollama.example"})
            with self.assertRaises(llm.LLMError):
                llm.chat("comercial", "", "prueba")
            http.assert_not_called()
            llm.set_cfg("comercial", {"provider": "ollama", "base_url": "http://localhost:11434", "model": "qwen3:8b"})
            self.assertTrue(llm.disponible("comercial"))
            self.assertEqual(llm.chat("comercial", "", "prueba"), "modelo local")
            self.assertEqual(http.call_count, 1)
        self.assertIsNone(llm._SinRedireccion().redirect_request(None, None, 307, "", {}, "https://external.example"))
        self.assertFalse(llm.es_local("http://localhost@external.example"))
        self.assertEqual(llm._url_local("http://localhost:11434/api/tags"), "http://127.0.0.1:11434/api/tags")
