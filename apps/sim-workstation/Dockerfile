# AW-HIL sim-workstation — Vue 3 + Vite frontend.
# Multi-stage: build the static bundle, then serve it with `vite preview`,
# which also proxies /api and /ws to the backend (see vite.config.ts).
# That proxy is what makes the workstation work in Docker: the browser only
# ever talks same-origin to :4173, and vite preview forwards API/WS calls
# to the platform-api container.
FROM node:24-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY tsconfig.json vite.config.ts index.html ./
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
COPY --from=build /app/vite.config.ts ./vite.config.ts
COPY --from=build /app/index.html ./index.html
COPY --from=build /app/dist ./dist

EXPOSE 4173

CMD ["npx", "vite", "preview", "--port", "4173", "--host"]
