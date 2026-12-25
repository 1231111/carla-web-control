import vue from '@vitejs/plugin-vue'
import { defineConfig, loadEnv } from 'vite'

// 开发与预览仅转发场景契约。生产静态站由场景服务托管。
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_SCENE_EDITOR_SERVICE_URL')
  const editor = env.VITE_SCENE_EDITOR_SERVICE_URL || 'http://127.0.0.1:8010'
  const proxy = {
    '^/api/v1/(scenarios|scene-pipeline|scene-editor)(?:/|\\?|$)': {
      target: editor, changeOrigin: false,
    },
  }
  return {
    plugins: [vue()],
    server: { port: 5174, host: true, strictPort: true, cors: false, proxy },
    preview: { port: 4174, host: true, strictPort: true, cors: false, proxy },
  }
})
