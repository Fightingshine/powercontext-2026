#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${PORT:-18881}"

if [[ -z "${PYTHON:-}" ]]; then
  if [[ -x "$ROOT/.venv/bin/python" ]]; then
    PYTHON="$ROOT/.venv/bin/python"
  elif [[ -x "$HOME/.local/share/obobob/venv/bin/python" ]]; then
    PYTHON="$HOME/.local/share/obobob/venv/bin/python"
  else
    PYTHON="python3"
  fi
fi

cd "$ROOT"
exec "$PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
