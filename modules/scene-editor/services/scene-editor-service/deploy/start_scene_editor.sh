#!/bin/sh
set -eu
cd "${1:-$(dirname "$0")/..}"
export SCENE_EDITOR_STATIC_DIR="$PWD/web/dist"
# Keep existing stores visible; new installs use state outside version folders.
if [ -z "${SCENE_EDITOR_MODELING_HOME:-}" ]; then
  if [ -f "$PWD/.source-checkout" ] && [ -d "$PWD/../../.modeling" ]; then
    SCENE_EDITOR_MODELING_HOME="$PWD/../../.modeling"
  elif [ -d "$PWD/.modeling" ]; then
    SCENE_EDITOR_MODELING_HOME="$PWD/.modeling"
  else
    SCENE_EDITOR_MODELING_HOME="${XDG_STATE_HOME:-$HOME/.local/state}/aw-hil/scene-editor/modeling"
  fi
fi
export SCENE_EDITOR_MODELING_HOME
mkdir -p "$SCENE_EDITOR_MODELING_HOME"
scene_python="$PWD/.venv/bin/python"
if [ ! -f "$scene_python" ] && [ -f "$PWD/.source-checkout" ] && [ -f "$PWD/../../.venv/bin/python" ]; then
  scene_python="$PWD/../../.venv/bin/python"
fi
cd api
exec "$scene_python" -I -B -m uvicorn app.site:app --app-dir . \
  --host 127.0.0.1 --port "${SCENE_EDITOR_PORT:-8010}" --workers 1
