/** Workflow navigation: one simulation workstation owns viewing, configuring
 * and running; legacy URLs redirect to the merged entry that replaced them. */
import { createRouter, createWebHistory, type RouteLocationRaw, type RouteRecordRaw, type RouteRecordSingleView } from 'vue-router'
import AdminLayout from './app/layout/AdminLayout.vue'
import NotFoundView from './app/views/NotFoundView.vue'
import { DASHBOARD_NAV } from './app/layout/nav'

declare module 'vue-router' {
  interface RouteMeta {
    title?: string
    module?: string
    icon?: string
    requiresAuth?: boolean
    standalone?: boolean
  }
}
const DashboardView = () => import('./modules/dashboard/views/DashboardView.vue')
const resourceView = () => import('./modules/resource-library/views/ResourceLibraryView.vue')
const tasksView = () => import('./modules/tasks/views/TasksView.vue')
const sceneEditorView = () => import('./modules/workstation/views/Workstation.vue')
const serviceConsoleView = () => import('./modules/service-consoles/views/ServiceConsoleView.vue')
const serviceRoute = (
  id: string, title: string, module: string,
): RouteRecordRaw => ({
  path: `services/${id}`, name: `service-${id}`, component: serviceConsoleView,
  props: { serviceId: id }, meta: { title, module, requiresAuth: false },
})
/** 独立部署的场景编辑模块地址。旧版编辑器只保留在 /scenario-editor/legacy。 */
export function sceneEditorExternalUrl(
  base: string | undefined, query: Record<string, unknown>, hash: string): string | null {
  if (!base) return null
  const url = new URL(base)
  for (const [k, v] of Object.entries(query)) if (v != null) url.searchParams.set(k, String(v))
  url.hash = hash
  return url.toString()
}
const defaultSceneEditorUrl = import.meta.env.DEV
  ? 'http://127.0.0.1:5174/'
  : 'http://127.0.0.1:8010/'
type PageLoader = () => Promise<{ default: unknown }>
const page = (path: string, title: string, component: PageLoader): RouteRecordRaw => ({
  path, name: path, component: component as RouteRecordSingleView['component'],
  meta: { title, module: path, requiresAuth: false },
})
/** Legacy URL -> merged destination. Query and hash survive the redirect so
 * record selection, run ids and deep links keep working. */
const legacyRedirect = (path: string, query: Record<string, string> = {}) =>
  (to: { query: Record<string, unknown>; hash: string }): RouteLocationRaw => ({
    path, query: { ...to.query, ...query } as Record<string, string>, hash: to.hash,
  })
const adminChildren: RouteRecordRaw[] = [
  { path: '', name: 'dashboard', component: DashboardView,
    meta: { title: DASHBOARD_NAV.title, module: 'dashboard', icon: 'dashboard', requiresAuth: false } },
  page('cloud-control', '云控调度', () => import('./modules/cloud-control/views/CloudControlView.vue')),
  page('scenarios', '场景库', () => import('./modules/scenarios/views/ScenariosView.vue')),
  page('tasks', '测试任务', tasksView),
  page('reports', '测评报告', () => import('./modules/reports/views/ReportsView.vue')),
  page('algorithms', '算法中心', () => import('./modules/algorithms/views/AlgorithmCenterView.vue')),
  page('resource-library', '车辆与环境', resourceView),
  page('projects', '项目', () => import('./modules/projects/views/ProjectsView.vue')),
  page('data-center', '数据中心', () => import('./modules/data-center/views/DataCenterPage.vue')),
  page('business-loop', '闭环验收', () => import('./modules/business-loop/views/BusinessLoopView.vue')),
  page('resources', '资源监控', () => import('./modules/resources/views/ResourcesView.vue')),
  page('system', '权限审计', () => import('./modules/system/views/SystemView.vue')),
  page('requirements', '能力注册', () => import('./modules/requirements/views/TenderRequirementsView.vue')),
  serviceRoute('management', '管理服务', 'service-management'),
  serviceRoute('scene-editor', '场景编辑服务', 'service-scene-editor'),
  serviceRoute('simulation', '仿真运行服务', 'service-simulation'),
  serviceRoute('algorithm', '算法运行服务', 'service-algorithm'),
  serviceRoute('cloud', '云控调度服务', 'service-cloud'),
  serviceRoute('data', '数据存储归档服务', 'service-data'),
  serviceRoute('resources', '资源监控服务', 'service-resources'),
  // Merged simulation windows: the workstation viewport and its run-control
  // panel replace the old live viewport / run-control pages.
  { path: 'simulation', name: 'simulation', redirect: to => legacyRedirect('/',
      ['lidar', 'sensor', 'sensors'].includes(String(to.query.view)) ? { panel: 'monitor' } : {})(to) },
  { path: 'closed-loop', name: 'closed-loop', redirect: legacyRedirect('/', { panel: 'control' }) },
  // Merged archive pages land on their parent page's tab.
  { path: 'vehicles', name: 'vehicles', redirect: legacyRedirect('/resource-library', { tab: 'vehicle' }) },
  { path: 'sensors', name: 'sensors', redirect: legacyRedirect('/resource-library', { tab: 'sensor' }) },
  { path: 'environments', name: 'environments', redirect: legacyRedirect('/resource-library', { tab: 'environment' }) },
  { path: 'test-plans', name: 'test-plans', redirect: legacyRedirect('/tasks', { tab: 'plans' }) },
  { path: 'evaluation', name: 'evaluation', redirect: legacyRedirect('/reports', { tab: 'results' }) },
  { path: 'metrics', name: 'metrics', redirect: legacyRedirect('/reports', { tab: 'metrics' }) },
  { path: 'evaluation-rules', name: 'evaluation-rules', redirect: legacyRedirect('/reports', { tab: 'rules' }) },
]
export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: AdminLayout, children: adminChildren },
    // The old standalone workstation is the same simulation window; send it
    // to the one workstation instead of keeping a second copy.
    { path: '/sim-workstation', name: 'sim-workstation',
      redirect: to => legacyRedirect('/',
        to.query.panel === 'control' ? { panel: 'control' } : {})(to) },
    { path: '/scenario-editor', name: 'scenario-editor', component: sceneEditorView,
      meta: { title: '场景编辑', standalone: true, requiresAuth: false },
      beforeEnter: to => {
        const external = sceneEditorExternalUrl(
          (import.meta.env.VITE_SCENE_EDITOR_URL as string | undefined) || defaultSceneEditorUrl,
          to.query, to.hash)
        if (external && typeof window !== 'undefined') { window.location.assign(external); return false }
        return true
      } },
    // Fixed legacy endpoint used by the independent scene editor.
    { path: '/scenario-editor/legacy', name: 'scenario-editor-legacy', component: sceneEditorView,
      meta: { title: '旧版场景编辑', standalone: true, requiresAuth: false } },
    { path: '/:pathMatch(.*)*', name: 'not-found', component: NotFoundView,
      meta: { title: '页面不存在', standalone: true, requiresAuth: false } },
  ],
})
