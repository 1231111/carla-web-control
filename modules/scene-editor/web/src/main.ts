import { createApp, h } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHistory, RouterView } from 'vue-router'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import '@aw-hil/editor-foundation/theme/tokens.css'
import { initTheme } from '@aw-hil/editor-foundation/theme/theme'
import LegacyEditor from './LegacyEditor.vue'
import PipelineStatus from './PipelineStatus.vue'
import EditorIdentityGate from './EditorIdentityGate.vue'
import { installEditorIdentityTransport } from './editorIdentity'

installEditorIdentityTransport()
initTheme()
const canvas = () => import('./CanvasEditor.vue')
const compose = () => import('./SceneComposer.vue')
const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: to => ({ path: '/compose', query: to.query, hash: to.hash }) },
    { path: '/canvas-legacy', component: canvas },
    { path: '/tools', component: () => import('./ToolStudio.vue') },
    { path: '/roads', component: () => import('./RoadStudio.vue') },
    { path: '/assets', component: () => import('./AssetLibrary.vue') },
    { path: '/compose', component: compose },
    { path: '/pipeline', component: PipelineStatus },
    { path: '/workstation', component: LegacyEditor },
    { path: '/:pathMatch(.*)*', redirect: '/compose' },
  ],
})
createApp({ render: () => h(EditorIdentityGate, null, { default: () => h(RouterView) }) })
  .use(createPinia()).use(router).use(ElementPlus).mount('#app')
