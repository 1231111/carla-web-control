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
  page('resource-library', '资源库', resourceView),
  page('projects', '项目', () => import('./modules/projects/views/ProjectsView.vue')),
  page('data-center', '数据中心', () => import('./modules/data-center/views/DataCenterPage.vue')),
  page('resources', '资源监控', () => import('./modules/resources/views/ResourcesView.vue')),
  page('system', '权限审计', () => import('./modules/system/views/SystemView.vue')),
  page('requirements', '能力注册', () => import('./modules/requirements/views/TenderRequirementsView.vue')),
  // Merged simulation windows: the workstation viewport and its run-control
  // panel replace the old live viewport / run-control pages.
  { path: 'simulation', name: 'simulation', redirect: to => legacyRedirect('/',
      ['lidar', 'sensor', 'sensors'].includes(String(to.query.view)) ? { panel: 'monitor' } : {})(to) },
  { path: 'closed-loop', name: 'closed-loop', redirect: legacyRedirect('/', { panel: 'control' }) },
  // Merged archive pages land on their parent page's tab.
  { path: 'vehicles', name: 'vehicles', redirect: legacyRedirect('/resource-library', { tab: 'vehicle' }) },
  { path: 'sensors', name: 'sensors', redirect: legacyRedirect('/resource-library', { tab: 'sensor' }) },
  { path: 'environments', name: 'environments', redirect: legacyRedirect('/resource-library', { tab: 'environment' }) },
  { path: 'algorithms', name: 'algorithms', redirect: legacyRedirect('/resource-library', { tab: 'algorithm' }) },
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
      meta: { title: '场景编辑', standalone: true, requiresAuth: false } },
    { path: '/:pathMatch(.*)*', name: 'not-found', component: NotFoundView,
      meta: { title: '页面不存在', standalone: true, requiresAuth: false } },
  ],
})
