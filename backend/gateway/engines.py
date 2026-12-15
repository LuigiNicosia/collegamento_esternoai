"""Dialogo con i motori: LM Studio, Strata, Unsloth o un altro gateway."""

import asyncio
import time
from urllib.parse import urlsplit

import httpx

from .config import Config
from .installed import engine_port, start_command, strata_models

MODELS_TIMEOUT = 5.0
GENERATION_TIMEOUT = 1800.0  # caricamento del modello + prompt lunghi
MODELS_CACHE_SECONDS = 10


class GatewayError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def is_embedding(model: str) -> bool:
    return "embed" in model.lower()


def is_local(engine: dict) -> bool:
    return urlsplit(engine["url"]).hostname in ("127.0.0.1", "localhost")


def lmstudio_label(model: dict) -> str:
    quant = (model.get("quantization") or {}).get("name")
    size = f"{model['size_bytes'] / 1e9:.1f} GB" if model.get("size_bytes") else None
    return " · ".join(filter(None, (model.get("display_name") or model["key"], quant, size)))


class Engines:
    def __init__(self, config: Config):
        self.config = config
        # trust_env=False: un proxy di sistema non deve intercettare le chiamate ai motori
        self.client = httpx.AsyncClient(trust_env=False)
        self._cache = None
        self._cached_at = 0.0

    def build(self, engine: dict, method: str, path: str, read_timeout: float, **kwargs):
        headers = kwargs.pop("headers", {})
        headers["Accept-Encoding"] = "identity"
        if engine.get("api_key"):
            headers["Authorization"] = "Bearer " + engine["api_key"]
        # in locale un motore risponde subito o è spento; via internet serve più tempo
        timeout = httpx.Timeout(read_timeout, connect=1.0 if is_local(engine) else 10.0, pool=None)
        return self.client.build_request(
            method, engine["url"].rstrip("/") + path, headers=headers, timeout=timeout, **kwargs
        )

    async def probe(self, engine_id: str, engine: dict) -> dict:
        """models: id da usare in chat. catalog: modelli che si possono scegliere.

        loaded: quelli in memoria, None se il motore non lo dice.
        """
        info = {
            "id": engine_id,
            "name": engine.get("name", engine_id),
            "online": False,
            "reachable": False,
            "can_start": False,
            "error": None,
            "models": [],
            "catalog": [],
            "loaded": None,
        }
        try:
            resp = await self.client.send(self.build(engine, "GET", "/v1/models", MODELS_TIMEOUT))
            info["reachable"] = True
            if resp.status_code in (401, 403):
                info["error"] = ("API key del motore mancante o errata. Sul computer del gateway "
                                 f"esegui il comando: chiave-motore {engine_id}")
            elif resp.status_code != 200:
                info["error"] = f"ha risposto con errore {resp.status_code}"
            else:
                rows = resp.json().get("data") or []
                info["models"] = [m["id"] for m in rows]
                info["catalog"] = [{"id": m["id"], "name": m["id"], "quant": m.get("quant")}
                                   for m in rows if not is_embedding(m["id"])]
                await self._read_loaded(engine_id, engine, rows, info)
                info["online"] = True
        except (httpx.HTTPError, httpx.InvalidURL):
            info["error"] = "spento o non raggiungibile"
        except (ValueError, KeyError, TypeError, AttributeError):
            info["error"] = "risposta non riconosciuta: controlla l'indirizzo in config.json"
        self._add_installed(engine_id, engine, info)
        return info

    async def _read_loaded(self, engine_id: str, engine: dict, rows: list, info: dict) -> None:
        if engine_id == "lmstudio":
            models = await self._lmstudio_models(engine)
            if models is not None:
                info["catalog"] = [{"id": m["key"], "name": lmstudio_label(m), "quant": None}
                                   for m in models if m.get("type") == "llm"]
                info["loaded"] = [m["key"] for m in models
                                  if m.get("type") == "llm" and m.get("loaded_instances")]
        elif engine_id == "strata":
            resp = await self.client.send(self.build(engine, "GET", "/health", MODELS_TIMEOUT))
            health = resp.json()
            info["loaded"] = [health["model"]] if health.get("loaded") else []
        elif engine_id == "unsloth":
            info["loaded"] = [m["id"] for m in rows if m.get("loaded")]

    def _add_installed(self, engine_id: str, engine: dict, info: dict) -> None:
        if not is_local(engine):
            return
        info["can_start"] = not info["reachable"] and bool(start_command(engine_id, engine_port(engine)))
        if engine_id == "strata" and (info["online"] or info["can_start"]):
            known = {m["id"] for m in info["catalog"]}
            info["catalog"] += [{"id": m, "name": m, "quant": None}
                                for m in strata_models() if m not in known]

    async def _lmstudio_models(self, engine: dict) -> list | None:
        resp = await self.client.send(self.build(engine, "GET", "/api/v1/models", MODELS_TIMEOUT))
        return resp.json()["models"] if resp.status_code == 200 else None  # versioni vecchie

    async def lmstudio_instances(self, engine: dict, key: str) -> list[str]:
        return [i["id"] for m in await self._lmstudio_models(engine) or [] if m["key"] == key
                for i in m.get("loaded_instances") or []]

    def forget(self) -> None:
        self._cache = None

    async def status(self, fresh: bool = True) -> list[dict]:
        recent = time.monotonic() - self._cached_at < MODELS_CACHE_SECONDS
        if not fresh and self._cache is not None and recent:
            return self._cache
        engines = self.config.get()["engines"]
        self._cache = list(await asyncio.gather(*(self.probe(i, e) for i, e in engines.items())))
        self._cached_at = time.monotonic()
        return self._cache

    async def resolve(self, requested) -> tuple[str, str]:
        """Dal nome richiesto a (id del motore, modello da passare al motore)."""
        config = self.config.get()
        if isinstance(requested, str) and ":" in requested:
            # "lmstudio:modello"; i ':' dentro i nomi dei modelli restano intatti
            prefix, model = requested.split(":", 1)
            if prefix in config["engines"] and model:
                return prefix, model

        default = config.get("default_engine")
        status = sorted(await self.status(fresh=False), key=lambda e: e["id"] != default)
        if requested in (None, "", "auto"):
            for engine in status:  # prima quello già in memoria
                if engine["loaded"]:
                    return engine["id"], engine["loaded"][0]
            for engine in status:
                for model in engine["models"]:
                    if not is_embedding(model):
                        return engine["id"], model
            raise GatewayError(503, "Nessun modello disponibile: avvia un motore sul PC di casa.")
        for engine in status:
            if requested in engine["models"]:
                return engine["id"], requested
        raise GatewayError(404, f"Modello '{requested}' non trovato. L'elenco è su GET /v1/models.")
