import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

// Backend target for the /api + /ws proxy. Local dev/preview default to
// localhost:8000; in Docker Compose set VITE_BACKEND_URL=http://platform-api:8000
// (see deploy/docker-compose.yml). The frontend itself only ever talks
// same-origin, so this one variable is what makes the workstation work
// both locally and in containers.
const backendUrl = (env: Record<string, string>) =>
  env.VITE_BACKEND_URL || 'http://localhost:8000'
const wsTarget = (url: string) => url.replace(/^http/, 'ws')

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const target = backendUrl(env)
  const proxy = {
    '/api': { target, changeOrigin: true },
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
