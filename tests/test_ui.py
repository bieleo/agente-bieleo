"""Ejecuta la pantalla (web/index.html) en Node con un navegador simulado contra el servidor real: detecta errores de plantillas y botones rotos."""
import shutil, subprocess, tempfile, threading, unittest
from pathlib import Path
from bieleo import agents, chat, db, fuentes, llm, publicidad, server, video
from tests.test_flow import wait

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which("node"), "Node no está instalado: se omite la prueba de la pantalla")
class TestUI(unittest.TestCase):
    def test_pantalla_completa(self):
        tmp = tempfile.TemporaryDirectory()
        db.DATA = Path(tmp.name)
        db.init()
        agents.PACE = 0
        bid = db.add_business({"name": "Pelu Marta", "activity": "Peluquería", "neighborhood": "Gràcia", "phone": "931234567", "address": "Carrer Verdi 5"}, True)[1]["id"]
        agents.request_web(bid)
        wait(bid)
        cart, vid = publicidad.crear(bid, "story"), video.crear(bid)
        fuentes.crear_pegar("Mi lista", "Pelu Marta; Carrer Verdi 5; 931; ; Gràcia; peluquería")
        llm.add_conexion({"nombre": "Local", "tipo": "ollama"})
        srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        r = subprocess.run(["node", "tests/ui_smoke.js", str(srv.server_address[1]), str(bid), str(cart), str(vid)], capture_output=True, text=True, cwd=ROOT, timeout=120)
        srv.shutdown()
        tmp.cleanup()
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-500:])


if __name__ == "__main__":
    unittest.main()
