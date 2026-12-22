#!/bin/sh
set -eu
cd "${1:-$(dirname "$0")/..}"
export SCENE_EDITOR_STATIC_DIR="$PWD/web/dist"
cd api
exec ../.venv/bin/python -I -B -m uvicorn app.site:app --app-dir . \
  --host 127.0.0.1 --port "${SCENE_EDITOR_PORT:-8010}" --workers 1
