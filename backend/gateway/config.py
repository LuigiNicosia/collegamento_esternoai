"""Configurazione (config.json) e chiavi di accesso."""

import copy
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

DEFAULT_CONFIG = {
    "host": "127.0.0.1",
    "port": 8787,
    "tailscale": True,  # aprilo e connettilo all'avvio
    "open_browser": True,  # apri la chat su questo computer all'avvio
    "default_engine": "lmstudio",
    "engines": {
        "lmstudio": {"name": "LM Studio", "url": "http://127.0.0.1:1234", "api_key": ""},
        "strata": {"name": "Strata", "url": "http://127.0.0.1:8080", "api_key": ""},
        "unsloth": {"name": "Unsloth", "url": "http://127.0.0.1:8888", "api_key": ""},
    },
    "keys": [],
}


class ConfigError(Exception):
    pass


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class Config:
    """Rilegge il file quando cambia: una chiave revocata smette subito di funzionare."""

    def __init__(self, path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._stamp = None
        self._data = None

    def get(self) -> dict:
        with self._lock:
            if not self.path.exists():
                self._write(DEFAULT_CONFIG)
            info = self.path.stat()
            stamp = (info.st_mtime_ns, info.st_size)
            if stamp != self._stamp:
                try:
                    self._data = json.loads(self.path.read_text(encoding="utf-8-sig"))
                    self._stamp = stamp
                except ValueError as exc:
                    if self._data is None:
                        raise ConfigError(f"{self.path} non è un JSON valido: {exc}") from exc
                    # file salvato a metà: resta valida l'ultima configurazione buona
            return self._data

    def edit(self) -> dict:
        """Copia modificabile, da passare poi a save()."""
        return copy.deepcopy(self.get())

    def save(self, data: dict) -> None:
        with self._lock:
            self._write(data)
            self._stamp = None

    def _write(self, data: dict) -> None:
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        temp.chmod(0o600)  # contiene le API key dei motori (su Windows non ha effetto)
        os.replace(temp, self.path)

    # --- chiavi di accesso: su disco c'è solo l'impronta

    def create_key(self, name: str) -> str:
        data = self.edit()
        if any(k["name"] == name for k in data["keys"]):
            raise ConfigError(f"Esiste già una chiave chiamata '{name}'.")
        key = "sk-casa-" + secrets.token_urlsafe(32)
        data["keys"].append(
            {"name": name, "sha256": hash_key(key), "created": time.strftime("%Y-%m-%d")}
        )
        self.save(data)
        return key

    def revoke_key(self, name: str) -> None:
        data = self.edit()
        kept = [k for k in data["keys"] if k["name"] != name]
        if len(kept) == len(data["keys"]):
            raise ConfigError(f"Nessuna chiave chiamata '{name}'.")
        data["keys"] = kept
        self.save(data)

    def is_valid_key(self, key: str) -> bool:
        digest = hash_key(key)
        # la lista confronta tutte le chiavi: il tempo non rivela quale corrisponde
        return any([hmac.compare_digest(digest, k["sha256"]) for k in self.get()["keys"]])
