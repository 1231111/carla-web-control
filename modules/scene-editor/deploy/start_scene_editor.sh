#!/bin/sh
set -eu
cd "${1:-$(dirname "$0")/..}"
export SCENE_EDITOR_STATIC_DIR="$PWD/web/dist"
# Keep existing stores visible; new installs use state outside version folders.
if [ -z "${SCENE_EDITOR_MODELING_HOME:-}" ]; then
  if [ -d "$PWD/.modeling" ]; then
    SCENE_EDITOR_MODELING_HOME="$PWD/.modeling"
  else
    SCENE_EDITOR_MODELING_HOME="${XDG_STATE_HOME:-$HOME/.local/state}/aw-hil/scene-editor/modeling"
  fi
fi
export SCENE_EDITOR_MODELING_HOME
mkdir -p "$SCENE_EDITOR_MODELING_HOME"
cd api
exec ../.venv/bin/python -I -B -m uvicorn app.site:app --app-dir . \
  --host 127.0.0.1 --port "${SCENE_EDITOR_PORT:-8010}" --workers 1
