# Experimental standalone contract harness, excluded from the registered
# deployment process set. Production catalog APIs run in platform-api:8000.
# Build context is the repository root.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    AW_HIL_ALGORITHM_CENTER_DIR=/var/lib/aw-hil/algorithm-center
WORKDIR /app
COPY modules/platform/services/platform-api/modules/algorithm_center/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt
COPY modules/platform/services/platform-api/modules/algorithm_center ./modules/algorithm_center
VOLUME ["/var/lib/aw-hil/algorithm-center"]
EXPOSE 18110
CMD ["uvicorn", "modules.algorithm_center.main:app", "--host", "0.0.0.0", "--port", "18110", "--workers", "1"]
