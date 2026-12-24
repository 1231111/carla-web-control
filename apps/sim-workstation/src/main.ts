import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import './shared/theme/tokens.css'
import { initTheme } from './shared/theme/theme'
import App from './App.vue'
import { router } from './router'
import { installPlatformTokenTransport } from './app/platformAuth'

// 亮/暗双主题：偏好本地记忆，无偏好跟随系统（未知默认暗色）；
// html.dark/html.light 驱动 tokens.css 与 admin-theme.css 的变量集。
initTheme()
installPlatformTokenTransport()

// 明确报错：Element Plus 未加载时不静默失败（P01 验收要求）。
if (!ElementPlus || typeof ElementPlus.install !== 'function') {
  throw new Error('[aw-hil] Element Plus 未加载：请检查 element-plus 是否已安装（npm install element-plus）。')
}

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(ElementPlus)
app.mount('#app')
