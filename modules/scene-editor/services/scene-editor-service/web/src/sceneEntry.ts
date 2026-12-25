import { h } from 'vue'
import type { RouteRecordRaw } from 'vue-router'

export interface SceneEntryTarget { id: string; versionId?: string }
const ID = /^[\w-](?:[\w.-]{0,126}[\w-])?$/u

/** Incoming links select exact platform identities; duplicate or partial identities never guess a scene. */
export function sceneEntryTarget(search: string): SceneEntryTarget | null {
  const query = new URLSearchParams(search)
  function identifier(key: 'scenarioId' | 'versionId') {
    const values = query.getAll(key)
    if (values.length > 1) throw new Error(`场景链接的 ${key} 参数重复，未打开场景`)
    if (!values.length) return undefined
    if (!ID.test(values[0])) throw new Error(`场景链接的 ${key} 编号无效，未打开场景`)
    return values[0]
  }
  const id = identifier('scenarioId'), versionId = identifier('versionId')
  if (!id && versionId) throw new Error('场景链接只有版本编号、缺少场景编号，未打开场景')
  return id ? { id, ...(versionId ? { versionId } : {}) } : null
}

export function sceneEditorRoutes(): RouteRecordRaw[] {
  return [
    { path: '/', redirect: to => ({ path: '/compose', query: to.query, hash: to.hash }) },
    { path: '/compose', name: 'scene-compose', component: () => import('./SceneComposer.vue') },
    { path: '/compose-standard', name: 'scene-compose-standard', component: () => import('./SceneComposerStandard.vue') },
    { path: '/tools', name: 'scene-tools', component: () => import('./ToolStudio.vue') },
    { path: '/roads', component: () => import('./RoadStudio.vue') },
    { path: '/assets', component: () => import('./AssetLibrary.vue') },
    { path: '/modeling', name: 'scene-modeling', component: () => import('./ModelingWorkbench.vue') },
    { path: '/pipeline', component: () => import('./PipelineStatus.vue') },
    { path: '/workstation', component: () => import('./LegacyEditor.vue') },
    { path: '/canvas-legacy', name: 'scene-canvas-legacy', component: () => import('./CanvasEditor.vue') },
    { path: '/:pathMatch(.*)*', name: 'scene-not-found', component: {
      render: () => h('main', { class: 'scene-entry-not-found', style: { padding: '32px', fontFamily: 'system-ui', color: '#F8FAFC', background: '#0B1120', minHeight: '100vh', boxSizing: 'border-box' } }, [
        h('h1', '页面不存在'), h('p', '这个地址没有场景编辑页面。'),
        h('a', { href: '/compose', style: { color: '#38BDF8' } }, '返回场景编辑'),
      ]),
    } },
  ]
}
