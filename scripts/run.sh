#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
[ -x "$here/.venv/bin/python" ] || { echo "Corre primeiro ./scripts/setup.sh"; exit 1; }
PYTHONPATH="$here" exec "$here/.venv/bin/python" -m invest "$@"
