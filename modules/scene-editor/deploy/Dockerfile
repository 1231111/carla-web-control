FROM node:24-bookworm-slim AS build
WORKDIR /editor/web
COPY vendor/ ../vendor/
COPY web/package*.json ./
RUN npm ci --include=dev --no-fund --no-audit
COPY web/ ./
ARG VITE_PLATFORM_WEB_URL
RUN npm run build

FROM python:3.12-slim
WORKDIR /editor/api
COPY api/requirements.lock ./
RUN python -m pip install --no-cache-dir -r requirements.lock && python -m pip check
COPY api/app/ app/
COPY --from=build /editor/web/dist/ /editor/web/dist/
ENV SCENE_EDITOR_STATIC_DIR=/editor/web/dist
USER 65534:65534
EXPOSE 8010
CMD ["python", "-I", "-B", "-m", "uvicorn", "app.site:app", "--app-dir", ".", "--host", "0.0.0.0", "--port", "8010"]
