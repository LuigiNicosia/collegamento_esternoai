"""Avvio del gateway e comandi per le chiavi. Con -h mostra l'aiuto."""

import argparse
import getpass
import sys
import threading
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn

from . import tailscale
from .api import create_app
from .config import Config, ConfigError

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"


def ask_engine_key(engine_id: str) -> str:
    return getpass.getpass(
        f"API key di {engine_id} (non si vede mentre la incolli, Invio se non serve): "
    ).strip()


def serve(config: Config) -> None:
    data = config.get()
    if not data["keys"]:
        key = config.create_key("principale")
        print("\n  La tua chiave di accesso (viene mostrata solo adesso, salvala):\n")
        print(f"    {key}\n")
    print(f"  Chat: http://{data['host']}:{data['port']}   (Ctrl+C per fermare)\n", flush=True)
    if data.get("tailscale", True):
        tailscale.start(data["port"])
    if data.get("open_browser", True):
        url = f"http://127.0.0.1:{data['port']}"
        timer = threading.Timer(1.5, webbrowser.open, [url])
        timer.daemon = True
        timer.start()
    uvicorn.run(create_app(config), host=data["host"], port=data["port"],
                log_level="info", server_header=False, timeout_graceful_shutdown=3)


def add_engine(config: Config, engine_id: str, url: str, name: str | None) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError("L'indirizzo deve iniziare con http:// o https://")
    if ":" in engine_id:
        raise ConfigError("L'id del motore non può contenere ':'.")
    url = url.rstrip("/").removesuffix("/v1")
    data = config.edit()
    data["engines"][engine_id] = {
        "name": name or engine_id, "url": url, "api_key": ask_engine_key(engine_id)
    }
    config.save(data)
    print(f"Motore '{engine_id}' salvato.")


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(prog="avvia", description="Gateway per le IA locali")
    commands = parser.add_subparsers(dest="command", metavar="comando")
    commands.add_parser("nuova-chiave", help="crea una chiave di accesso").add_argument("nome")
    commands.add_parser("elenca-chiavi", help="mostra i nomi delle chiavi")
    commands.add_parser("revoca-chiave", help="elimina una chiave").add_argument("nome")
    commands.add_parser("chiave-motore", help="salva la API key di un motore").add_argument("motore")
    add = commands.add_parser("aggiungi-motore", help="aggiunge o sostituisce un motore")
    add.add_argument("id")
    add.add_argument("url")
    add.add_argument("--nome")
    args = parser.parse_args()

    config = Config(CONFIG_PATH)
    try:
        if args.command is None:
            serve(config)
        elif args.command == "nuova-chiave":
            print(config.create_key(args.nome))
            print("Salvala adesso: non verrà più mostrata.")
        elif args.command == "elenca-chiavi":
            for key in config.get()["keys"]:
                print(f"{key['name']}  (creata il {key['created']})")
        elif args.command == "revoca-chiave":
            config.revoke_key(args.nome)
            print(f"Chiave '{args.nome}' revocata.")
        elif args.command == "chiave-motore":
            data = config.edit()
            if args.motore not in data["engines"]:
                raise ConfigError(f"Motori disponibili: {', '.join(data['engines'])}")
            data["engines"][args.motore]["api_key"] = ask_engine_key(args.motore)
            config.save(data)
            print("Salvata.")
        elif args.command == "aggiungi-motore":
            add_engine(config, args.id, args.url, args.nome)
    except ConfigError as exc:
        raise SystemExit(str(exc))


if __name__ == "__main__":
    main()
