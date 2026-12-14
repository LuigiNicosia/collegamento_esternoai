"""Dialogo con i motori: LM Studio, Strata, Unsloth o un altro gateway."""

import asyncio
import time
from urllib.parse import urlsplit

import httpx

from .config import Config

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
        local = urlsplit(engine["url"]).hostname in ("127.0.0.1", "localhost")
        # in locale un motore risponde subito o è spento; via internet serve più tempo
        timeout = httpx.Timeout(read_timeout, connect=1.0 if local else 10.0, pool=None)
        return self.client.build_request(
            method, engine["url"].rstrip("/") + path, headers=headers, timeout=timeout, **kwargs
        )

    async def _probe(self, engine_id: str, engine: dict) -> dict:
        info = {
            "id": engine_id,
            "name": engine.get("name", engine_id),
            "online": False,
            "error": None,
            "models": [],
        }
        try:
            resp = await self.client.send(self.build(engine, "GET", "/v1/models", MODELS_TIMEOUT))
            if resp.status_code in (401, 403):
                info["error"] = "API key del motore mancante o errata"
            elif resp.status_code != 200:
                info["error"] = f"ha risposto con errore {resp.status_code}"
            else:
                info["models"] = [m["id"] for m in resp.json().get("data") or []]
                info["online"] = True
        except (httpx.HTTPError, httpx.InvalidURL):
            info["error"] = "spento o non raggiungibile"
        except (ValueError, KeyError, TypeError, AttributeError):
            info["error"] = "risposta non riconosciuta: controlla l'indirizzo in config.json"
        return info

    async def status(self, fresh: bool = True) -> list[dict]:
        recent = time.monotonic() - self._cached_at < MODELS_CACHE_SECONDS
        if not fresh and self._cache is not None and recent:
            return self._cache
        engines = self.config.get()["engines"]
        self._cache = list(await asyncio.gather(*(self._probe(i, e) for i, e in engines.items())))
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
            for engine in status:
                for model in engine["models"]:
                    if not is_embedding(model):
                        return engine["id"], model
            raise GatewayError(503, "Nessun modello disponibile: avvia un motore sul PC di casa.")
        for engine in status:
            if requested in engine["models"]:
                return engine["id"], requested
        raise GatewayError(404, f"Modello '{requested}' non trovato. L'elenco è su GET /v1/models.")
