#!/usr/bin/env bash
# Run the AW-HIL platform API (uses the repo venv at ../../.venv).
set -e
cd "$(dirname "$0")"
exec ../../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --reload
