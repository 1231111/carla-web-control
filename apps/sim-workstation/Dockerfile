# AW-HIL sim-workstation — Vue 3 + Vite frontend.
# Multi-stage: build the static bundle, then serve it with `vite preview`,
# which sends /api, /engine-api and /engine-ws through platform-api.
FROM node:24-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY tsconfig.json vite.platform.config.ts dev-proxy.ts index.html ./
COPY src ./src
COPY public ./public
RUN npm run build

FROM node:24-alpine AS runtime

WORKDIR /app
ENV NODE_ENV=production

# vite preview needs vite + the config (which imports @vitejs/plugin-vue),
# so copy the full installed tree from the build stage, not just dist/.
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/package.json ./package.json
COPY --from=build /app/vite.platform.config.ts ./vite.platform.config.ts
COPY --from=build /app/dev-proxy.ts ./dev-proxy.ts
COPY --from=build /app/index.html ./index.html
COPY --from=build /app/dist ./dist

EXPOSE 4173

CMD ["node", "node_modules/vite/bin/vite.js", "preview", "--config", "vite.platform.config.ts", "--port", "4173", "--host", "--strictPort"]
