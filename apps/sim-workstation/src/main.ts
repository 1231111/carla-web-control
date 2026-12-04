import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import './shared/theme/tokens.css'
import App from './App.vue'
import { router } from './router'

// Element Plus 深色主题的 css-vars 只在 html.dark 下生效；P01 在此加 dark 类，
// 并由 src/shared/theme/tokens.css 覆盖 --el-* 变量为平台色值。
document.documentElement.classList.add('dark')

// 明确报错：Element Plus 未加载时不静默失败（P01 验收要求）。
if (!ElementPlus || typeof ElementPlus.install !== 'function') {
  throw new Error('[aw-hil] Element Plus 未加载：请检查 element-plus 是否已安装（npm install element-plus）。')
}

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(ElementPlus)
app.mount('#app')
