import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'
import { managementProxy } from './dev-proxy'

// Backend target for the /api + /ws proxy. Local dev/preview default to
// localhost:8000; in Docker Compose set VITE_BACKEND_URL=http://platform-api:8000
// (see deploy/docker-compose.yml). The frontend itself only ever talks
// same-origin, so this one variable is what makes the workstation work
// both locally and in containers.
const backendUrl = (env: Record<string, string>) =>
  env.VITE_BACKEND_URL || 'http://127.0.0.1:8000'
const wsTarget = (url: string) => url.replace(/^http/, 'ws')

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const target = backendUrl(env)
  const engineTarget = env.VITE_ENGINE_BACKEND_URL || 'http://127.0.0.1:8001'
  const proxy = {
    '/engine-api': { target: engineTarget, changeOrigin: true,
      rewrite: (path: string) => path.replace(/^\/engine-api(?=\/|$)/, '/api') },
    '/engine-ws': { target: wsTarget(engineTarget), ws: true, changeOrigin: true,
      rewrite: (path: string) => path.replace(/^\/engine-ws(?=\/|\?|$)/, '/ws') },
    '/api': managementProxy(target),
    '/ws': { target: wsTarget(target), ws: true, changeOrigin: true }
  }
  return {
    plugins: [vue()],
    server: {
      port: 5173,
      host: true,
      proxy
    },
    // vite preview previously had no proxy, so in Docker the workstation
    // (served on :4173) had nowhere to forward /api and /ws to. The
    // preview proxy below fixes that; local `npm run preview` is unchanged.
    preview: { port: 4173, host: true, proxy }
  }
})
