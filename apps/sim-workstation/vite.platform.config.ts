import type { IncomingMessage } from 'node:http'
import vue from '@vitejs/plugin-vue'
import { defineConfig, loadEnv, type ProxyOptions } from 'vite'
import { managementProxy, EXAM_LONG_READ_PATTERN, EXAM_PAGE_READ_PATTERN } from './dev-proxy'

// Preserve Host and Origin. The bridge verifies them against the configured
// workstation origins, including requests without Origin from a local browser.
function invalidSource(req: IncomingMessage) {
  const seen = new Set<string>()
  for (let i = 0; i < req.rawHeaders.length; i += 2) {
    const name = req.rawHeaders[i].toLowerCase()
    if (name.startsWith('x-forwarded-') || ['forwarded', 'via', 'x-real-ip', 'x-aistar-execution-key'].includes(name)) return true
    if (seen.has(name) && ['host', 'origin', 'x-aw-user', 'content-type'].includes(name)) return true
    seen.add(name)
  }
  return !seen.has('host')
}

export function platformTransport(env: Record<string, string>) {
  const endpoint = new URL(env.VITE_BACKEND_URL || 'http://127.0.0.1:8000')
  if (!['http:', 'https:'].includes(endpoint.protocol) || endpoint.username || endpoint.password
    || endpoint.pathname !== '/' || endpoint.search || endpoint.hash || endpoint.port === '8001') {
    throw new Error('VITE_BACKEND_URL must be the platform-api HTTP(S) origin, without credentials, path or gateway port')
  }
  const target = endpoint.origin
  function route(path: '/api' | '/engine-api' | '/engine-ws', timeoutMs = 12000): ProxyOptions {
    const ws = path === '/engine-ws'
    const upstream = managementProxy(ws ? target.replace(/^http/, 'ws') : target, timeoutMs)
    return {
      ...upstream, ws, xfwd: false, changeOrigin: false, rewriteWsOrigin: false,
      prependPath: false, followRedirects: false,
      // The longest native spawn operation has a 30 s application deadline.
      proxyTimeout: path === '/engine-api' ? 32000 : upstream.proxyTimeout,
      bypass(req) {
        if (ws || !req.url?.startsWith(path + '/') || invalidSource(req)) return false
      },
      configure(proxy, options) {
        upstream.configure?.(proxy, options)
        if (path === '/engine-api') {
          proxy.on('proxyRes', res => {
            // Startup must distinguish this route from an older direct gateway proxy.
            res.headers['x-aw-workstation-proxy'] = 'platform-api'
          })
        }
        // Upgrades do not run Vite's HTTP bypass hook.
        if (ws) proxy.on('proxyReqWs', (outgoing, incoming, socket) => {
          if (incoming.url !== path || invalidSource(incoming)) {
            outgoing.destroy()
            socket.destroy()
          }
        })
      },
    }
  }
  // Vite selects the first matching route. Separate proxy instances/options
  // avoid node-http-proxy replacing a request-specific socket timeout.
  return { [EXAM_PAGE_READ_PATTERN]: route('/api', 30000), [EXAM_LONG_READ_PATTERN]: route('/api', 180000),
    '/api': route('/api'), '/engine-api': route('/engine-api'), '/engine-ws': route('/engine-ws') }
}

export default defineConfig(({ mode }) => {
  const proxy = platformTransport(loadEnv(mode, process.cwd(), 'VITE_BACKEND_URL'))
  return {
    plugins: [vue()],
    server: { port: 5173, host: true, cors: false, proxy },
    preview: { port: 4173, host: true, cors: false, proxy },
  }
})
