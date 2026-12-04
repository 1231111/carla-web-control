/** Tender-aligned Vue multi-page application; workstation remains standalone. */
import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import AdminLayout from './app/layout/AdminLayout.vue'
import NotFoundView from './app/views/NotFoundView.vue'
import DashboardView from './modules/dashboard/views/DashboardView.vue'
import { ADMIN_NAV_ITEMS } from './app/layout/nav'

declare module 'vue-router' {
  interface RouteMeta {
    title?: string
    module?: string
    icon?: string
    requiresAuth?: boolean
    standalone?: boolean
  }
}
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
  'closed-loop': () => import('./modules/live-engine/views/LiveControlView.vue'),
  'cloud-control': () => import('./modules/cloud-control/views/CloudControlView.vue'),
  evaluation: evaluationView, metrics: evaluationView, 'evaluation-rules': evaluationView,
  reports: () => import('./modules/reports/views/ReportsView.vue'),
  'data-center': () => import('./modules/data-center/views/DataCenterPage.vue'),
  resources: () => import('./modules/resources/views/ResourcesView.vue'),
  system: () => import('./modules/system/views/SystemView.vue'),
  requirements: () => import('./modules/requirements/views/TenderRequirementsView.vue'),
}
const pageProps: Record<string, Record<string, string>> = {
  vehicles: { resourceType: 'vehicle' }, sensors: { resourceType: 'sensor' }, environments: { resourceType: 'environment' },
  'test-plans': { section: 'plans' }, tasks: { section: 'tasks' },
  evaluation: { section: 'results' }, metrics: { section: 'metrics' }, 'evaluation-rules': { section: 'rules' },
}
const adminChildren: RouteRecordRaw[] = [
  { path: '', name: 'dashboard', component: DashboardView,
    meta: { title: '管理首页', module: 'dashboard', icon: 'dashboard', requiresAuth: false } },
  ...ADMIN_NAV_ITEMS.map((item): RouteRecordRaw => item.module === 'simulation' ? {
    path: item.path.slice(1), name: item.name, redirect: '/sim-workstation',
    meta: { title: item.title, module: item.module, icon: item.icon, requiresAuth: false },
  } : ({
    path: item.path.slice(1), name: item.name,
    component: views[item.module as keyof typeof views], props: pageProps[item.module] ?? {},
    meta: { title: item.title, module: item.module, icon: item.icon, requiresAuth: false },
  })),
  // Preserve existing bookmarks without adding a second resource data model.
  { path: 'resource-library', name: 'resource-library', component: resourceView,
    meta: { title: '资源库', module: 'resource-library', requiresAuth: false } },
]
export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: AdminLayout, children: adminChildren },
    { path: '/sim-workstation', name: 'sim-workstation', component: workstationView,
      meta: { title: '仿真工作站', standalone: true, requiresAuth: false } },
    { path: '/scenario-editor', name: 'scenario-editor', component: sceneEditorView,
      meta: { title: '场景草稿编辑', standalone: true, requiresAuth: false } },
    { path: '/demo-run-control', name: 'demo-run-control', component: () => import('./modules/closed-loop/views/ClosedLoopView.vue'),
      meta: { title: '演示Run控制', standalone: true, requiresAuth: false } },
    { path: '/:pathMatch(.*)*', name: 'not-found', component: NotFoundView,
      meta: { title: '页面不存在', standalone: true, requiresAuth: false } },
  ],
})
