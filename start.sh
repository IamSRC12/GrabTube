#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
[ -f .env ] || cp .env.example .env
[ -d .venv ] || uv venv --python 3.12
uv pip install --python .venv/bin/python -q -r backend/requirements.txt
if command -v node >/dev/null; then
  (cd frontend && { [ -d node_modules ] || npm install; } && npm run build)
fi
echo "Starting GrabTube on http://localhost:5001 ..."
exec .venv/bin/python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 5001
