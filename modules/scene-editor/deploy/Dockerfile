FROM node:24-bookworm-slim AS build
WORKDIR /editor/web
COPY vendor/ ../vendor/
COPY web/package*.json ./
RUN npm ci --include=dev --no-fund --no-audit
COPY web/ ./
ARG VITE_PLATFORM_WEB_URL
RUN npm run build

FROM python:3.12-slim-bookworm
WORKDIR /editor/api
COPY --from=build /usr/local/bin/node /usr/local/bin/node
# Same Debian release as the Node build stage; no global npm runtime install.
COPY --from=build /usr/lib/*-linux-gnu/libstdc++.so.6* /usr/local/lib/
COPY --from=build /usr/lib/*-linux-gnu/libgcc_s.so.1 /usr/local/lib/
RUN ldconfig
COPY api/requirements.lock ./
RUN python -m pip install --no-cache-dir -r requirements.lock && python -m pip check
COPY api/app/ app/
COPY contracts/ /editor/contracts/
COPY tools/roadgen/ /editor/tools/roadgen/
COPY tools/esmini/ /editor/tools/esmini/
COPY tools/blender/ /editor/tools/blender/
COPY tools/modeling_import.py /editor/tools/modeling_import.py
COPY tools/content_pack/pipeline.py /editor/tools/content_pack/pipeline.py
COPY --from=build /editor/web/dist/ /editor/web/dist/
RUN mkdir -p /var/lib/aw-hil/modeling && chown 65534:65534 /var/lib/aw-hil/modeling
ENV SCENE_EDITOR_STATIC_DIR=/editor/web/dist \
    SCENE_EDITOR_MODELING_HOME=/var/lib/aw-hil/modeling
VOLUME ["/var/lib/aw-hil/modeling"]
USER 65534:65534
EXPOSE 8010
CMD ["python", "-I", "-B", "-m", "uvicorn", "app.site:app", "--app-dir", ".", "--host", "0.0.0.0", "--port", "8010", "--workers", "1"]
