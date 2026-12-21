#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
(cd services/scene-editor-service && python3 -m uvicorn app.main:app --port "${SCENE_EDITOR_PORT:-8010}") &
cd apps/scene-editor && npm run dev
