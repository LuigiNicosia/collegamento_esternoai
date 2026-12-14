#!/bin/bash
# Avvio su Mac (e Linux): doppio clic, oppure  bash avvia.command [comando]
cd "$(dirname "$0")/backend" || exit 1

PY=""
for c in python3.14 python3.13 python3.12 python3.11 python3.10 python3 \
         /opt/homebrew/bin/python3 /usr/local/bin/python3; do
  if command -v "$c" >/dev/null 2>&1 &&
     "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    PY="$c"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "Serve Python 3.10 o superiore. Scaricalo da https://www.python.org/downloads/macos/ e riprova."
  exit 1
fi

# ambiente separato da quello di Windows, così la cartella si può copiare tra i due
VENV=".venv-unix"
if ! "$VENV/bin/python" -c '' 2>/dev/null; then
  "$PY" -m venv --clear "$VENV" || exit 1
fi
if ! cmp -s requirements.txt "$VENV/installato.txt"; then
  echo "Installo le librerie (solo la prima volta)..."
  "$VENV/bin/python" -m pip install --disable-pip-version-check -q -r requirements.txt || exit 1
  cp requirements.txt "$VENV/installato.txt"
fi
exec "$VENV/bin/python" -m gateway "$@"
