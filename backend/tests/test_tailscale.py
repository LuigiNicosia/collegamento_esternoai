"""Prova l'avvio di Tailscale con una CLI finta: non tocca quella vera."""

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gateway import tailscale  # noqa: E402

SERVE = {"Web": {"pc.rete.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8787"}}}}}


class TailscaleTest(unittest.TestCase):
    def connect(self, states, serve=None, after_up="Running"):
        """states: stati letti uno dopo l'altro, l'ultimo si ripete."""
        states = list(states)
        self.calls = []

        def run(cli, *args, timeout=10):
            self.calls.append(args[0])
            if args[0] == "up":
                states[:] = [after_up]
            if args[0] == "status":
                data = {"BackendState": states.pop(0) if len(states) > 1 else states[0]}
            else:
                data = serve
            return SimpleNamespace(stdout=json.dumps(data))

        clock = iter(range(0, 10000, 5))
        with mock.patch.object(tailscale, "find_cli", return_value="tailscale"), \
             mock.patch.object(tailscale, "run", run), \
             mock.patch.object(tailscale, "open_app") as self.open_app, \
             mock.patch.object(tailscale.time, "sleep"), \
             mock.patch.object(tailscale.time, "monotonic", lambda: next(clock)):
            return tailscale.connect(8787)

    def test_gia_connesso(self):
        self.assertIn("https://pc.rete.ts.net", self.connect(["Running"], SERVE))
        self.open_app.assert_not_called()

    def test_apre_app(self):
        self.assertIn("connesso", self.connect(["NoState", "Starting", "Running"], SERVE))
        self.open_app.assert_called_once()
        self.assertNotIn("up", self.calls)

    def test_disconnesso(self):
        self.assertIn("https://pc.rete.ts.net", self.connect(["Stopped"], SERVE))
        self.assertIn("up", self.calls)

    def test_login(self):
        self.assertIn("accedere", self.connect(["NeedsLogin"]))
        self.assertNotIn("up", self.calls)

    def test_non_si_connette(self):
        self.assertIn("non riesco", self.connect(["Stopped"], after_up="Stopped"))

    def test_serve_da_configurare(self):
        self.assertIn("serve --bg 8787", self.connect(["Running"]))

    def test_non_installato(self):
        with mock.patch.object(tailscale, "find_cli", return_value=None):
            self.assertIn("non installato", tailscale.connect(8787))


if __name__ == "__main__":
    unittest.main()
