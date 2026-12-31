#!/bin/bash
# Construit dist/Braise.app, une application autonome pour ce type de Mac (Apple silicon).
set -euo pipefail
cd "$(dirname "$0")/.."
if pgrep -qf "$PWD/dist/Braise.app/Contents/MacOS/Braise"; then
  echo "Braise est ouverte : quitte-la, puis relance ce script." >&2
  exit 1
fi
uv run --quiet python scripts/make_icon.py
uv run --quiet python scripts/compile_engine.py
uv run --quiet pyinstaller --noconfirm --log-level WARN --distpath dist --workpath build scripts/Braise.spec
du -sh dist/Braise.app
