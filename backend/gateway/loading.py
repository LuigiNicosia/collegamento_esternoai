"""Scelta del motore e del modello: avvia il motore, libera la memoria e carica.

Le impostazioni (contesto, GPU, ...) non passano da qui: ogni motore usa le proprie.
I comandi eseguiti sono fissi: dal browser arrivano solo l'id del motore e un modello
che deve comparire nell'elenco del motore.
"""

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx

from .engines import Engines, GatewayError, is_local
from .installed import engine_port, start_command, strata_dirs

START_TIMEOUT = 90.0
LOAD_TIMEOUT = 1800.0
LOGS = Path(__file__).resolve().parent.parent / "logs"


def error_text(data) -> str | None:
    """Il messaggio d'errore nei formati dei vari motori, None se è andata bene."""
    if not isinstance(data, dict):
        return None
    # Unsloth può rispondere 200 e mettere l'errore alla fine del corpo
    error = data.get("_deferred_error") or data.get("error") or data.get("detail")
    if isinstance(error, dict):
        error = error.get("message") or error.get("detail") or error
    if error and not isinstance(error, str):
        error = json.dumps(error, ensure_ascii=False)
    return error or None


class Loader:
    """Un caricamento alla volta. Lo stato si legge da qualsiasi dispositivo."""

    def __init__(self, engines: Engines):
        self.engines = engines
        self.state = {"status": "idle", "engine": None, "model": None, "step": "", "error": None}
        self._task = None
        self._processes: dict[str, subprocess.Popen] = {}

    def request(self, engine_id, model) -> dict:
        if self.state["status"] == "loading":
            raise GatewayError(409, "C'è già un caricamento in corso.")
        if not isinstance(engine_id, str) or engine_id not in self.engines.config.get()["engines"]:
            raise GatewayError(404, "Motore sconosciuto.")
        if model is not None and not isinstance(model, str):
            raise GatewayError(400, "Modello non valido.")
        self.state = {"status": "loading", "engine": engine_id, "model": model,
                      "step": "Controllo i motori…", "error": None}
        self._task = asyncio.create_task(self._run(engine_id, model))
        return self.state

    def _step(self, text: str) -> None:
        self.state = {**self.state, "step": text}

    async def _run(self, engine_id: str, model: str | None) -> None:
        try:
            await self._load(engine_id, model)
            self.state = {**self.state, "status": "ready", "step": ""}
        except GatewayError as exc:
            self.state = {**self.state, "status": "error", "step": "", "error": exc.message}
        except Exception as exc:  # lo stato non deve restare fermo su "loading"
            self.state = {**self.state, "status": "error", "step": "",
                          "error": f"Errore imprevisto: {type(exc).__name__}: {exc}"}
        finally:
            self.engines.forget()

    async def _load(self, engine_id: str, model: str | None) -> None:
        engine = self.engines.config.get()["engines"][engine_id]
        name = engine.get("name", engine_id)
        info = await self.engines.probe(engine_id, engine)
        if not info["online"]:
            info = await self._start(engine_id, engine, info, model)
        if model is None or info["loaded"] is None:
            return  # bastava accenderlo, o è un motore che gestisce da sé i modelli
        if model not in [m["id"] for m in info["catalog"]]:
            raise GatewayError(404, f"{name} non ha il modello '{model}'.")

        label = next(m["name"] for m in info["catalog"] if m["id"] == model)
        self._step("Libero la memoria…")
        for other_id, other in self.engines.config.get()["engines"].items():
            if other_id != engine_id and is_local(other) and is_local(engine):
                other_info = await self.engines.probe(other_id, other)
                for loaded in other_info["loaded"] or []:
                    await self._unload(other_id, other, loaded)
        if model in info["loaded"]:
            return

        if engine_id == "strata":
            if model not in info["models"]:  # ogni server Strata ha un solo modello
                await self._restart_strata(engine, model)
            self._step(f"{name} sta caricando {label}…")
            await self._post(engine, "/load", {})
        elif engine_id == "lmstudio":
            for loaded in info["loaded"]:
                await self._unload(engine_id, engine, loaded)
            self._step(f"{name} sta caricando {label}…")
            await self._post(engine, "/api/v1/models/load", {"model": model})
        else:
            self._step(f"{name} sta caricando {label}…")
            body = {"model_path": model, "use_saved_settings": True}
            quant = next(m.get("quant") for m in info["catalog"] if m["id"] == model)
            if quant and model.lower().endswith(":" + quant.lower()):
                body.update(model_path=model[:-len(quant) - 1], gguf_variant=quant)
            await self._post(engine, "/api/inference/load", body)

    async def _post(self, engine: dict, path: str, body: dict) -> None:
        name = engine.get("name", "Il motore")
        try:
            resp = await self.engines.client.send(
                self.engines.build(engine, "POST", path, LOAD_TIMEOUT, json=body))
            data = resp.json()
        except httpx.HTTPError:
            raise GatewayError(502, f"{name} ha interrotto la connessione.")
        except ValueError:
            data = None
        error = error_text(data)
        if resp.status_code == 409 and not error:
            error = "sta ancora scrivendo una risposta, riprova quando ha finito."
        if error or resp.status_code >= 400:
            raise GatewayError(502, f"{name}: {error or f'errore {resp.status_code}'}")

    async def _unload(self, engine_id: str, engine: dict, model: str) -> None:
        if engine_id == "strata":
            await self._post(engine, "/unload", {})
        elif engine_id == "unsloth":
            await self._post(engine, "/api/inference/unload", {"model_path": model})
        elif engine_id == "lmstudio":
            for instance in await self.engines.lmstudio_instances(engine, model):
                await self._post(engine, "/api/v1/models/unload", {"instance_id": instance})

    # --- processi

    async def _start(self, engine_id: str, engine: dict, info: dict, model: str | None) -> dict:
        name = engine.get("name", engine_id)
        if info["reachable"]:  # acceso, ma rifiuta la chiave o risponde male
            raise GatewayError(502, f"{name}: {info['error']}")
        command = start_command(engine_id, engine_port(engine), model) if is_local(engine) else None
        if command is None:
            raise GatewayError(502, f"{name} è spento e non posso avviarlo da qui: aprilo sul suo computer.")
        self._step(f"Avvio {name}…")
        LOGS.mkdir(exist_ok=True)
        log = LOGS / f"{engine_id}.log"
        try:
            with log.open("wb") as output:
                process = subprocess.Popen(
                    command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                    cwd=strata_dirs()[0] if engine_id == "strata" else None)
        except OSError as exc:
            raise GatewayError(502, f"{name} non si avvia: {exc}")
        if engine_id != "lmstudio":  # lms accende il servizio e termina
            self._processes[engine_id] = process
        end = time.monotonic() + START_TIMEOUT
        while time.monotonic() < end:
            await asyncio.sleep(1)
            info = await self.engines.probe(engine_id, engine)
            if info["online"]:
                return info
            if info["reachable"]:
                raise GatewayError(502, f"{name}: {info['error']}")
            if process.poll():
                break
        raise GatewayError(502, f"{name} non si è avviato. I dettagli sono in {log}")

    async def _restart_strata(self, engine: dict, model: str) -> None:
        if "strata" not in self._processes:
            raise GatewayError(409, "Strata è già aperto con un altro modello: chiudilo e riprova.")
        await self._post(engine, "/unload", {})
        await self._stop("strata")
        info = await self.engines.probe("strata", engine)
        await self._start("strata", engine, info, model)

    async def _stop(self, engine_id: str) -> None:
        process = self._processes.pop(engine_id)
        if process.poll() is not None:
            return
        if sys.platform == "win32":  # anche i processi figli, che occupano la GPU
            await asyncio.to_thread(subprocess.run, ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                                    capture_output=True)
        else:
            process.terminate()
        await asyncio.to_thread(process.wait, 15)

    async def close(self) -> None:
        """Chiude solo i motori accesi da questo gateway."""
        if self._task:
            self._task.cancel()
        for engine_id in list(self._processes):
            try:
                await self._stop(engine_id)
            except (OSError, subprocess.SubprocessError):
                pass
