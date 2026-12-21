import vue from '@vitejs/plugin-vue'
import { defineConfig, loadEnv } from 'vite'
import path from 'node:path'
// 独立部署：场景契约走编辑服务，其余引擎/平台接口走主平台。
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_')
  const editor = env.VITE_SCENE_EDITOR_SERVICE_URL || 'http://127.0.0.1:8010'
  const platform = env.VITE_BACKEND_URL || 'http://127.0.0.1:8000'
  return { plugins: [vue()],
    resolve: { alias: { '@workstation': path.resolve(__dirname, '../sim-workstation/src') } },
    server: { port: 5174, host: true, fs: { allow: ['..'] }, proxy: {
      '/api/v1/scenarios': { target: editor, changeOrigin: false },
      '/api/v1/scene-pipeline': { target: editor, changeOrigin: false },
      '/api/v1/scene-editor': { target: editor, changeOrigin: false },
      '/api': { target: platform, changeOrigin: false },
      '/engine-api': { target: platform, changeOrigin: false },
      '/engine-ws': { target: platform.replace(/^http/, 'ws'), ws: true, changeOrigin: false },
    } },
    preview: { port: 4174, host: true } }
})
