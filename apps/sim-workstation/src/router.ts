/** Tender-aligned Vue multi-page application; workstation remains standalone. */
import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import AdminLayout from './app/layout/AdminLayout.vue'
import NotFoundView from './app/views/NotFoundView.vue'
import { ADMIN_NAV_ITEMS, DASHBOARD_NAV } from './app/layout/nav'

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
const evaluationView = () => import('./modules/evaluation/views/EvaluationView.vue')
const tasksView = () => import('./modules/tasks/views/TasksView.vue')
const workstationView = () => import('./modules/live-engine/views/LiveWorkstationView.vue')
const sceneEditorView = () => import('./modules/workstation/views/Workstation.vue')
const views = {
  projects: () => import('./modules/projects/views/ProjectsView.vue'),
  scenarios: () => import('./modules/scenarios/views/ScenariosView.vue'),
  vehicles: resourceView, sensors: resourceView, environments: resourceView,
  algorithms: () => import('./modules/algorithms/views/AlgorithmsView.vue'),
  'test-plans': tasksView, tasks: tasksView,
  'cloud-control': () => import('./modules/cloud-control/views/CloudControlView.vue'),
  evaluation: evaluationView, metrics: evaluationView, 'evaluation-rules': evaluationView,
  reports: () => import('./modules/reports/views/ReportsView.vue'),
  'data-center': () => import('./modules/data-center/views/DataCenterPage.vue'),
  resources: () => import('./modules/resources/views/ResourcesView.vue'),
  system: () => import('./modules/system/views/SystemView.vue'),
  requirements: () => import('./modules/requirements/views/TenderRequirementsView.vue'),
  simulation: workstationView,
  'closed-loop': () => import('./modules/closed-loop/views/ClosedLoopView.vue'),
}
const pageProps: Record<string, Record<string, string>> = {}
/** Merged menu entries: legacy URLs redirect to the parent page's tab. */
const mergedRedirects: Record<string, { path: string; query: Record<string, string> }> = {
  vehicles: { path: '/resource-library', query: { tab: 'vehicle' } },
  sensors: { path: '/resource-library', query: { tab: 'sensor' } },
  environments: { path: '/resource-library', query: { tab: 'environment' } },
  'test-plans': { path: '/tasks', query: { tab: 'plans' } },
  metrics: { path: '/evaluation', query: { tab: 'metrics' } },
  'evaluation-rules': { path: '/evaluation', query: { tab: 'rules' } },
}
const adminChildren: RouteRecordRaw[] = [
  { path: '', name: 'dashboard', component: DashboardView,
    meta: { title: DASHBOARD_NAV.title, module: 'dashboard', icon: 'dashboard', requiresAuth: false } },
  // 每个菜单落到自己的页面：实时仿真视口与车辆运行控制不再借道独立工作站。
  ...ADMIN_NAV_ITEMS.map((item): RouteRecordRaw => mergedRedirects[item.module]
    ? { path: item.path.slice(1), name: item.name,
        redirect: to => ({ ...mergedRedirects[item.module], query: { ...mergedRedirects[item.module].query, ...to.query } }) }
    : {
        path: item.path.slice(1), name: item.name,
        component: views[item.module as keyof typeof views], props: pageProps[item.module] ?? {},
        meta: { title: item.title, module: item.module, icon: item.icon, requiresAuth: false },
      }),
  // Preserve existing bookmarks without adding a second resource data model.
  { path: 'resource-library', name: 'resource-library', component: resourceView,
    meta: { title: '资源库', module: 'resource-library', requiresAuth: false } },
]
export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: AdminLayout, children: adminChildren },
    { path: '/sim-workstation', name: 'sim-workstation', component: workstationView,
      props: route => ({ showControls: route.query.panel === 'control' }),
      meta: { title: '仿真工作站', standalone: true, requiresAuth: false } },
    { path: '/scenario-editor', name: 'scenario-editor', component: sceneEditorView,
      meta: { title: '场景草稿编辑', standalone: true, requiresAuth: false } },
    { path: '/:pathMatch(.*)*', name: 'not-found', component: NotFoundView,
      meta: { title: '页面不存在', standalone: true, requiresAuth: false } },
  ],
})
