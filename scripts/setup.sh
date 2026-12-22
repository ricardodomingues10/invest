#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
command -v python3 >/dev/null || { echo "Instala o Python: sudo apt install python3 python3-venv"; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "É preciso Python 3.11 ou mais recente (tens $(python3 -V))."; exit 1; }
[ -x .venv/bin/pip ] || python3 -m venv .venv || { echo "Falta o venv: sudo apt install python3-venv"; exit 1; }
echo "A instalar as dependências (pode demorar uns minutos)..."
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
if [ -d .git ]; then install -m 755 scripts/pre-commit .git/hooks/pre-commit; fi
echo "Pronto. Experimenta: ./scripts/run.sh demo"
