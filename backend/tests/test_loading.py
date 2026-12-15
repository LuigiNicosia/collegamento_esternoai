"""Prova scelta e caricamento dei modelli con motori finti: non accende quelli veri."""

import json
import logging
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gateway import engines as engines_module  # noqa: E402
from gateway import loading  # noqa: E402
from gateway.config import Config  # noqa: E402
from gateway.engines import Engines, GatewayError  # noqa: E402

logging.getLogger("asyncio").setLevel(logging.ERROR)  # in debug segnala ogni passo lento


class Fake(BaseHTTPRequestHandler):
    """Un server per motore: server.kind dice quale, server.loaded cosa ha in memoria."""

    def log_message(self, *args):
        pass

    def reply(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        s = self.server
        if s.locked:
            return self.reply({}, 401)
        if self.path == "/health":
            return self.reply({"model": s.models[0], "loaded": bool(s.loaded)})
        if self.path == "/api/v1/models":
            return self.reply({"models": [
                {"type": "llm", "key": m, "display_name": m.upper(),
                 "loaded_instances": [{"id": m + "#1"}] if m in s.loaded else []} for m in s.models]})
        self.reply({"data": [
            {"id": m, "loaded": m in s.loaded, "quant": m.partition(":")[2] or None} for m in s.models]})

    def do_POST(self):
        s = self.server
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        s.log.append((s.kind, self.path, body))
        if s.failure:
            return self.reply(*s.failure)
        if "unload" in self.path:
            s.loaded = []
        else:
            s.loaded = [body.get("model") or body.get("model_path") or s.models[0]]
        self.reply({"status": "ok"})


class LoadingTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.log = []
        self.fakes = {
            "lmstudio": self.fake("lmstudio", ["a", "b"]),
            "strata": self.fake("strata", ["s"]),
            "unsloth": self.fake("unsloth", ["org/u:Q4"]),
        }
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Config(Path(temp.name) / "config.json")
        self.config.save({"keys": [], "default_engine": "lmstudio", "engines": {
            i: {"name": i, "url": f"http://127.0.0.1:{f.server_port}", "api_key": ""}
            for i, f in self.fakes.items()}})
        # i motori installati davvero su questo computer non devono entrare nei test
        self.command = None
        for module in (engines_module, loading):
            patch = mock.patch.object(module, "start_command", lambda *a: self.command)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(engines_module, "strata_models", lambda: {"s": Path(), "s2": Path()})
        patch.start()
        self.addCleanup(patch.stop)

    def fake(self, kind, models):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        server.daemon_threads = True
        server.kind, server.models, server.loaded = kind, models, []
        server.log, server.failure, server.locked = self.log, None, False
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    async def asyncSetUp(self):
        self.engines = Engines(self.config)
        self.loader = loading.Loader(self.engines)

    async def asyncTearDown(self):
        await self.loader.close()
        await self.engines.client.aclose()

    async def load(self, engine, model):
        self.loader.request(engine, model)
        await self.loader._task
        return self.loader.state

    async def test_libera_gli_altri_motori_prima_di_caricare(self):
        self.fakes["lmstudio"].loaded = ["a"]
        self.assertEqual((await self.load("strata", "s"))["status"], "ready")
        self.assertEqual([x[:2] for x in self.log],
                         [("lmstudio", "/api/v1/models/unload"), ("strata", "/load")])
        self.assertEqual(self.log[0][2], {"instance_id": "a#1"})

    async def test_lmstudio_cambia_modello(self):
        self.fakes["lmstudio"].loaded = ["a"]
        self.assertEqual((await self.load("lmstudio", "b"))["status"], "ready")
        self.assertEqual(self.fakes["lmstudio"].loaded, ["b"])
        self.assertEqual(self.log[-1][2], {"model": "b"})  # nessuna impostazione nostra

    async def test_gia_caricato_non_ricarica(self):
        self.fakes["lmstudio"].loaded = ["a"]
        self.assertEqual((await self.load("lmstudio", "a"))["status"], "ready")
        self.assertEqual(self.log, [])

    async def test_unsloth_usa_le_sue_impostazioni(self):
        self.assertEqual((await self.load("unsloth", "org/u:Q4"))["status"], "ready")
        self.assertEqual(self.log[-1][2], {
            "model_path": "org/u", "gguf_variant": "Q4", "use_saved_settings": True})

    async def test_errori_del_motore(self):
        cases = {
            "lmstudio": (({"error": {"message": "memoria finita"}}, 500), "b"),
            "unsloth": (({"_deferred_error": {"status_code": 500, "detail": "memoria finita"}}, 200), "org/u:Q4"),
        }
        for engine, (failure, model) in cases.items():
            self.fakes[engine].failure = failure
            state = await self.load(engine, model)
            self.assertEqual(state["status"], "error")
            self.assertIn("memoria finita", state["error"])

    async def test_richieste_non_valide(self):
        self.assertIn("non ha il modello", (await self.load("lmstudio", "../x"))["error"])
        self.assertEqual(self.log, [])
        for engine in ("ignoto", None, ["x"]):
            with self.assertRaises(GatewayError):
                self.loader.request(engine, "a")

    async def test_un_caricamento_alla_volta(self):
        self.loader.request("lmstudio", "a")
        with self.assertRaises(GatewayError) as caught:
            self.loader.request("strata", "s")
        self.assertEqual(caught.exception.status, 409)
        await self.loader._task

    async def test_chiave_mancante(self):
        self.fakes["unsloth"].locked = True
        self.command = ["non-deve-partire"]
        self.assertIn("chiave-motore unsloth", (await self.load("unsloth", None))["error"])

    async def test_strata_aperto_da_altri_non_viene_chiuso(self):
        self.assertIn("chiudilo", (await self.load("strata", "s2"))["error"])

    async def test_auto_preferisce_il_modello_in_memoria(self):
        self.fakes["strata"].loaded = ["s"]
        self.assertEqual(await self.engines.resolve("auto"), ("strata", "s"))

    async def test_motore_che_non_parte(self):
        data = self.config.edit()
        data["engines"]["lmstudio"]["url"] = "http://127.0.0.1:1"
        self.config.save(data)
        self.assertIn("aprilo", (await self.load("lmstudio", None))["error"])
        self.command = [sys.executable, "-c", "raise SystemExit(3)"]
        with tempfile.TemporaryDirectory() as logs, mock.patch.object(loading, "LOGS", Path(logs)):
            self.assertIn("non si è avviato", (await self.load("lmstudio", None))["error"])


if __name__ == "__main__":
    unittest.main()
