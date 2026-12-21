import { createApp, h } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHistory, RouterView } from 'vue-router'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import '@workstation/shared/theme/tokens.css'
import { initTheme } from '@workstation/shared/theme/theme'
import Workstation from '@workstation/modules/workstation/views/Workstation.vue'
import PipelineStatus from './PipelineStatus.vue'
import CanvasEditor from './CanvasEditor.vue'
initTheme()
const router = createRouter({ history: createWebHistory(),
  routes: [{ path: '/', component: CanvasEditor }, { path: '/pipeline', component: PipelineStatus }, { path: '/workstation', component: Workstation }, { path: '/:pathMatch(.*)*', component: CanvasEditor }] })
createApp({ render: () => h(RouterView) }).use(createPinia()).use(router).use(ElementPlus).mount('#app')
