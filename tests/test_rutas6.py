import json
import threading
import urllib.error
import urllib.request
from unittest.mock import patch

from bieleo import chat, server
from tests.test_fase3 import Base


class TestPuertasYHerramientas(Base):
    def test_accesos_chat_solo_herramientas_gratuitas(self):
        for frase, destino in (("Abre 8B","8b"), ("Abre Openverse","openverse"), ("Abre FFmpeg","ffmpeg")):
            r=chat.hablar("coordinador",frase)
            self.assertEqual(r["enlaces"][0]["herramienta"],destino)
        self.assertNotIn("/api/privado",json.dumps(chat.hablar("coordinador","Ayuda")))

    def test_privado_una_vez_y_sin_api_de_agentes(self):
        with server.ThreadingHTTPServer(("127.0.0.1",0),server.H) as srv:
            threading.Thread(target=srv.serve_forever,daemon=True).start()
            origin=f"http://127.0.0.1:{srv.server_port}"
            base="/api/privado/modelo-manual"
            def req(path, method="GET", body=None, hdr=None):
                raw=json.dumps(body).encode() if body is not None else None
                headers={"Content-Type":"application/json",**(hdr or {})}
                try:
                    with urllib.request.urlopen(urllib.request.Request(origin+path,raw,headers,method=method),timeout=4) as r:
                        return r.status,json.load(r)
                except urllib.error.HTTPError as e:
                    return e.status,json.load(e)
            same={"Sec-Fetch-Site":"same-origin","Origin":origin}
            try:
                self.assertEqual(req(base)[0],403)
                self.assertEqual(req(base,"PUT",{},dict(same,Origin="https://otro.example"))[0],403)
                with patch("bieleo.tokens_privados._post",return_value="Respuesta simulada") as provider:
                    self.assertEqual(req(base,"PUT",{"base_url":"https://provider.example/v1","modelo":"modelo-prueba","api_key":"clave-prueba"},same)[0],200)
                    self.assertNotIn("clave-prueba",json.dumps(req("/api/ia")[1]))
                    self.assertNotIn("provider.example",json.dumps(req("/api/ia")[1]))
                    code,p=req(base+"/preparar","POST",{"texto":"Solo este texto"},same)
                    self.assertEqual(code,200)
                    provider.assert_not_called()
                    self.assertEqual(req(base+"/ejecutar","POST",{"id":p["id"],"confirmar":False},same)[0],400)
                    self.assertEqual(req(base+"/ejecutar","POST",{"id":p["id"],"confirmar":True},same)[1],{"texto":"Respuesta simulada"})
                    self.assertEqual(req(base+"/ejecutar","POST",{"id":p["id"],"confirmar":True},same)[0],400)
                    self.assertEqual(provider.call_count,1)
            finally:
                srv.shutdown()
