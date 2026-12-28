import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'
import { managementProxy, EXAM_LONG_READ_PATTERN, EXAM_PAGE_READ_PATTERN } from './dev-proxy'

// Backend target for the management /api proxy. Local dev/preview default to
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
    [EXAM_PAGE_READ_PATTERN]: managementProxy(target, 30000),
    [EXAM_LONG_READ_PATTERN]: managementProxy(target, 180000),
    '/engine-api': { target: engineTarget, changeOrigin: true,
      rewrite: (path: string) => path.replace(/^\/engine-api(?=\/|$)/, '/api') },
    '/engine-ws': { target: wsTarget(engineTarget), ws: true, changeOrigin: true,
      rewrite: (path: string) => path.replace(/^\/engine-ws(?=\/|\?|$)/, '/ws') },
    '/api': managementProxy(target),
  }
  return {
    plugins: [vue()],
    server: {
      port: 5173,
      host: true,
      proxy
    },
    preview: { port: 4173, host: true, proxy }
  }
})
