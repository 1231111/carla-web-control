# AW-HIL platform-api — FastAPI backend (Demo / CARLA adapters)
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY modules/platform/services/platform-api/requirements.txt .
RUN pip install -r requirements.txt

COPY modules/platform/services/platform-api/app ./app
COPY modules/platform/services/platform-api/modules ./modules
# Locked public transport dependency, also declared in release.json. Other
# services' private source is never part of this process image.
COPY cluster_runtime/__init__.py cluster_runtime/transport.py ./cluster_runtime/

EXPOSE 8000

# No --reload in the image: this is the runnable service, not the dev loop.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
