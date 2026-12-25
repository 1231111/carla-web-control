#!/usr/bin/env bash
# Run the AW-HIL platform API (uses the repo venv at ../../../../.venv).
set -e
cd "$(dirname "$0")"
export AW_HIL_AUTH_REDIS_URL="${AW_HIL_AUTH_REDIS_URL:-redis://127.0.0.1:6379/1}"
export AW_HIL_REQUIRE_PLATFORM_SESSION=1
exec ../../../../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --reload
