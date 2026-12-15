"""Motori installati su questo computer e comandi per accenderli."""

import json
import os
import shutil
import sys
from pathlib import Path
from urllib.parse import urlsplit

EXE = ".exe" if sys.platform == "win32" else ""


def strata_dirs() -> tuple[Path, Path]:
    local = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    return local / "Programs/Strata/control", local / "Strata/install"


def strata_models() -> dict[str, Path]:
    """Un file di configurazione per ogni modello installato con Strata."""
    found = {}
    for path in sorted(strata_dirs()[1].glob("strata-*.json")):
        try:
            found[json.loads(path.read_text(encoding="utf-8-sig"))["model_name"]] = path
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def start_command(engine_id: str, port: int, model: str | None = None) -> list[str] | None:
    """Il comando che accende il motore, None se non è installato qui."""
    if engine_id == "lmstudio":
        path = shutil.which("lms") or Path.home() / f".lmstudio/bin/lms{EXE}"
        args = ["server", "start", "--port", str(port)]
    elif engine_id == "unsloth":
        path = Path.home() / f".unsloth/studio/bin/unsloth{EXE}"
        args = ["studio", "--silent", "--port", str(port)]
    elif engine_id == "strata":
        models = strata_models()
        config = models.get(model) or next(iter(models.values()), None)
        path = strata_dirs()[0] / "python/python.exe"
        if config is None:
            return None
        args = [str(strata_dirs()[0] / "serve/server.py"), "--engine", "strata",
                "--config", str(config), "--port", str(port), "--lazy"]
    else:
        return None
    return [str(path), *args] if Path(path).exists() else None


def engine_port(engine: dict) -> int:
    parts = urlsplit(engine["url"])
    return parts.port or (443 if parts.scheme == "https" else 80)
