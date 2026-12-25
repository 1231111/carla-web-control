import { createApp, h } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHistory, RouterView } from 'vue-router'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import '@aw-hil/editor-foundation/theme/tokens.css'
import './base.css'
import { initTheme } from '@aw-hil/editor-foundation/theme/theme'
import { sceneEditorRoutes } from './sceneEntry'
import EditorIdentityGate from './EditorIdentityGate.vue'
import { installEditorIdentityTransport } from './editorIdentity'

installEditorIdentityTransport()
initTheme()
const router = createRouter({
  history: createWebHistory(),
  routes: sceneEditorRoutes(),
})
createApp({ render: () => h(EditorIdentityGate, null, { default: () => h(RouterView) }) })
  .use(createPinia()).use(router).use(ElementPlus).mount('#app')
