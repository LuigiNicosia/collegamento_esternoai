"""Apre Tailscale all'avvio del gateway e mostra l'indirizzo da usare fuori casa."""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

MAC_APP = Path("/Applications/Tailscale.app")


def find_cli() -> str | None:
    found = shutil.which("tailscale")
    if found:
        return found
    if sys.platform == "win32":
        path = Path(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tailscale", "tailscale.exe")
    else:
        path = MAC_APP / "Contents/MacOS/Tailscale"
    return str(path) if path.exists() else None


def run(cli: str, *args: str, timeout: float = 10) -> subprocess.CompletedProcess:
    return subprocess.run(
        [cli, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
        encoding="utf-8", errors="replace",
        env={**os.environ, "TAILSCALE_BE_CLI": "1"},  # su Mac l'app e la CLI sono lo stesso file
    )


def read_json(cli: str, *args: str) -> dict:
    """Vuoto se il servizio non risponde (ancora)."""
    try:
        return json.loads(run(cli, *args).stdout) or {}
    except (ValueError, subprocess.TimeoutExpired):
        return {}


def open_app(cli: str) -> None:
    if sys.platform == "win32":
        app = Path(cli).with_name("tailscale-ipn.exe")
        if app.exists():
            os.startfile(app)
    elif MAC_APP.exists():
        subprocess.run(["open", "-g", "-a", str(MAC_APP)], check=False)


def wait_state(cli: str, seconds: float) -> dict:
    """Aspetta che Tailscale sia connesso o che serva il login."""
    end = time.monotonic() + seconds
    while True:
        status = read_json(cli, "status", "--json")
        if status.get("BackendState") in ("Running", "NeedsLogin") or time.monotonic() >= end:
            return status
        time.sleep(1)


def served_url(serve: dict, port: int) -> str | None:
    """L'indirizzo https che `tailscale serve` inoltra alla porta del gateway."""
    for host, site in (serve.get("Web") or {}).items():
        proxy = ((site.get("Handlers") or {}).get("/") or {}).get("Proxy", "")
        if proxy.rstrip("/").endswith(f":{port}"):
            return "https://" + host.removesuffix(":443")
    return None


def connect(port: int) -> str:
    """Apre e connette Tailscale. Restituisce il messaggio da mostrare."""
    cli = find_cli()
    if cli is None:
        return "non installato, la chat funziona solo su questo computer. https://tailscale.com/download"
    status = read_json(cli, "status", "--json")
    if status.get("BackendState") != "Running":
        open_app(cli)
        status = wait_state(cli, 15)
        if status.get("BackendState") not in ("Running", "NeedsLogin"):
            run(cli, "up", "--timeout=20s", timeout=30)
            status = wait_state(cli, 5)
    if status.get("BackendState") == "NeedsLogin":
        return "devi accedere. Fallo dall'icona di Tailscale, poi riavvia il gateway."
    if status.get("BackendState") != "Running":
        return "non riesco a connettermi. Controlla l'app Tailscale."
    url = served_url(read_json(cli, "serve", "status", "--json"), port)
    if url:
        return f"connesso. Da fuori casa: {url}"
    return ("connesso. Per usare la chat da fuori casa esegui una volta, "
            f"in un terminale da amministratore: tailscale serve --bg {port}")


def start(port: int) -> None:
    """In sottofondo: il gateway parte subito e funziona anche senza Tailscale."""
    def work():
        try:
            message = connect(port)
        except (OSError, subprocess.SubprocessError) as exc:
            message = f"avvio non riuscito ({exc})"
        print(f"\n  Tailscale: {message}\n", flush=True)

    threading.Thread(target=work, daemon=True).start()
