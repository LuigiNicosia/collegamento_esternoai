"""Prova il gateway vero (uvicorn) davanti a un motore finto.

Dalla cartella backend:  python -m unittest discover tests
"""

import http.client
import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gateway.api import create_app  # noqa: E402
from gateway.config import Config  # noqa: E402


class FakeEngine(BaseHTTPRequestHandler):
    last = None
    stopped = threading.Event()

    def log_message(self, *args):
        pass

    def reply(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(200, {"data": [{"id": "text-embed"}, {"id": "org/modello:q4"}]})

    def wait_close(self):
        self.connection.settimeout(10)
        try:
            closed = not self.connection.recv(1)
        except TimeoutError:
            closed = False
        except ConnectionError:
            closed = True
        if closed:
            FakeEngine.stopped.set()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeEngine.last = (self.path, body, str(self.headers))
        if self.headers.get("Authorization") != "Bearer chiave-motore":
            return self.reply(401, {"error": "no"})
        if body.get("prova") == "prompt-lungo":
            return self.wait_close()
        if not body.get("stream"):
            return self.reply(200, {"ok": True})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(b"data: uno\n\n")
        self.wfile.flush()
        if body.get("prova") == "stop-a-meta":
            return self.wait_close()
        time.sleep(0.6)
        self.wfile.write(b"data: due\n\n")


class GatewayTest(unittest.TestCase):
    def setUp(self):
        FakeEngine.stopped.clear()
        self.engine = ThreadingHTTPServer(("127.0.0.1", 0), FakeEngine)
        self.engine.daemon_threads = True
        threading.Thread(target=self.engine.serve_forever, daemon=True).start()
        self.temp = tempfile.TemporaryDirectory()
        self.config = Config(Path(self.temp.name) / "config.json")
        self.config.save({
            "default_engine": "spento", "keys": [],
            "engines": {
                "spento": {"name": "Spento", "url": "http://127.0.0.1:1", "api_key": ""},
                "finto": {"name": "Finto", "api_key": "chiave-motore",
                          "url": f"http://127.0.0.1:{self.engine.server_port}"},
            },
        })
        self.key = self.config.create_key("test")
        self.server = uvicorn.Server(uvicorn.Config(
            create_app(self.config), host="127.0.0.1", port=0, log_level="error",
            timeout_graceful_shutdown=1))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.02)
        self.port = self.server.servers[0].sockets[0].getsockname()[1]

    def tearDown(self):
        self.server.should_exit = True
        self.thread.join(10)
        self.engine.shutdown()
        self.engine.server_close()
        self.temp.cleanup()

    def open(self, method, path, body=None, key=None, header="Authorization"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        key = self.key if key is None else key
        headers = {header: ("Bearer " if header == "Authorization" else "") + key} if key else {}
        conn.request(method, path, json.dumps(body) if body is not None else None, headers)
        return conn

    def call(self, *args, **kwargs):
        resp = self.open(*args, **kwargs).getresponse()
        return resp.status, resp.read()

    def test_senza_chiave_non_si_entra(self):
        for key in ("", "sbagliata"):
            self.assertEqual(self.call("GET", "/v1/models", key=key)[0], 401)
            self.assertEqual(self.call("GET", "/api/engines", key=key)[0], 401)
            self.assertEqual(self.call("GET", "/api/load", key=key)[0], 401)
            self.assertEqual(self.call("POST", "/api/load", {}, key=key)[0], 401)
            for path in ("chat/completions", "completions", "responses", "messages", "embeddings"):
                self.assertEqual(self.call("POST", "/v1/" + path, {}, key=key)[0], 401)

    def test_chiavi(self):
        self.assertNotIn(self.key, self.config.path.read_text())
        self.assertEqual(self.call("GET", "/v1/models")[0], 200)
        self.config.revoke_key("test")
        self.assertEqual(self.call("GET", "/v1/models")[0], 401)

    def test_stato_non_rivela_segreti(self):
        status, raw = self.call("GET", "/api/engines")
        self.assertEqual(status, 200)
        self.assertNotIn(b"chiave-motore", raw)
        self.assertEqual([e["online"] for e in json.loads(raw)["engines"]], [False, True])

    def test_instradamento(self):
        for asked in ("finto:org/modello:q4", "org/modello:q4", "auto", None):
            status, _ = self.call("POST", "/v1/messages", {"model": asked}, header="x-api-key")
            self.assertEqual(status, 200)
            path, body, headers = FakeEngine.last
            self.assertEqual((path, body["model"]), ("/v1/messages", "org/modello:q4"))
            self.assertNotIn(self.key, headers)

    def test_errori(self):
        chat = "/v1/chat/completions"
        self.assertEqual(self.call("POST", chat, {"model": "ignoto"})[0], 404)
        self.assertEqual(self.call("POST", chat, {"model": "spento:x"})[0], 502)
        self.assertEqual(self.call("POST", chat, ["x"])[0], 400)
        self.assertIn(self.call("POST", "/unload", {})[0], (404, 405))
        self.assertEqual(self.call("GET", "/../config.json")[0], 404)
        self.assertEqual(self.call("GET", "/..%2f..%2fconfig.json")[0], 404)

    def test_chiave_del_motore_errata(self):
        data = self.config.edit()
        data["engines"]["finto"]["api_key"] = "vecchia"
        self.config.save(data)
        status, raw = self.call("POST", "/v1/chat/completions", {"model": "finto:m"})
        self.assertEqual(status, 502)
        self.assertIn("chiave-motore finto", json.loads(raw)["error"]["message"])

    def test_streaming_non_bufferizzato(self):
        resp = self.open("POST", "/v1/chat/completions", {"model": "auto", "stream": True}).getresponse()
        started = time.monotonic()
        self.assertEqual(resp.read1(), b"data: uno\n\n")
        self.assertLess(time.monotonic() - started, 0.4)
        self.assertEqual(resp.read(), b"data: due\n\n")

    def test_stop_prima_del_primo_token(self):
        conn = self.open("POST", "/v1/chat/completions", {"model": "finto:m", "prova": "prompt-lungo"})
        time.sleep(0.5)
        conn.close()
        self.assertTrue(FakeEngine.stopped.wait(5))

    def test_stop_a_meta_risposta(self):
        conn = self.open("POST", "/v1/chat/completions",
                         {"model": "finto:m", "stream": True, "prova": "stop-a-meta"})
        resp = conn.getresponse()
        self.assertEqual(resp.read1(), b"data: uno\n\n")
        resp.close()
        conn.close()
        self.assertTrue(FakeEngine.stopped.wait(5))

    def test_gateway_in_cascata(self):
        """Il Mac può usare come motore il gateway del PC di casa."""
        data = self.config.edit()
        data["engines"]["casa"] = {"name": "PC", "url": f"http://127.0.0.1:{self.port}", "api_key": self.key}
        self.config.save(data)
        self.assertEqual(self.call("POST", "/v1/chat/completions", {"model": "casa:finto:m"})[0], 200)
        self.assertEqual(FakeEngine.last[1]["model"], "m")


if __name__ == "__main__":
    unittest.main()
