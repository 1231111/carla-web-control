/** Current business routes; removed pages have no redirect or retained shell. */
import { createRouter, createWebHistory, type RouteLocationRaw, type RouteRecordRaw, type RouteRecordSingleView } from 'vue-router'
import AdminLayout from './app/layout/AdminLayout.vue'
import NotFoundView from './app/views/NotFoundView.vue'
import { DASHBOARD_NAV } from './app/layout/nav'
import { sceneEditorExternalUrl } from './app/sceneEditorEntry'
import LoginView from './app/views/LoginView.vue'
import { createSceneEditorGrant, getPlatformSession, PLATFORM_SESSION_EXPIRED_EVENT,
  PlatformAuthError, safeInternalRedirect, type PlatformSession } from './app/platformAuth'
import { setApiActor } from './api'
export { sceneEditorExternalUrl } from './app/sceneEditorEntry'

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
const sceneAssetsView = () => import('./modules/scene-assets/views/SceneAssetsView.vue')
const tasksView = () => import('./modules/tasks/views/TasksView.vue')
const examCenterView = () => import('./modules/algorithms/views/ExamCenterView.vue')
const sceneEditorEntry = () => import('./app/views/SceneEditorEntry.vue')
const serviceConsoleView = () => import('./modules/service-consoles/views/ServiceConsoleView.vue')
const serviceRoute = (
  id: string, title: string, module: string,
): RouteRecordRaw => ({
  path: `services/${id}`, name: `service-${id}`, component: serviceConsoleView,
  props: { serviceId: id }, meta: { title, module, requiresAuth: true },
})
type PageLoader = () => Promise<{ default: unknown }>
const page = (path: string, title: string, component: PageLoader): RouteRecordSingleView => ({
  path, name: path, component: component as RouteRecordSingleView['component'],
  meta: { title, module: path, requiresAuth: true },
})
const adminChildren: RouteRecordRaw[] = [
  { path: '', name: 'dashboard', component: DashboardView,
    meta: { title: DASHBOARD_NAV.title, module: 'dashboard', icon: 'dashboard', requiresAuth: true } },
  page('cloud-control', '云控调度', () => import('./modules/cloud-control/views/CloudControlView.vue')),
  page('scene-assets', '场景与资产', sceneAssetsView),
  page('tasks', '测试任务', tasksView),
  page('reports', '测评报告', () => import('./modules/reports/views/ReportsView.vue')),
  { ...page('algorithms', '被测对象', examCenterView), props: { objectCenter: true } },
  { path: 'ai-exam', name: 'ai-exam', component: examCenterView, meta: { title: 'AI 考试', module: 'algorithms', requiresAuth: true } },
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

]
export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'login', component: LoginView,
      meta: { title: '登录', standalone: true, requiresAuth: false } },
    { path: '/', component: AdminLayout, children: adminChildren },
    { path: '/scenario-editor', name: 'scenario-editor', component: sceneEditorEntry,
      meta: { title: '场景编辑', standalone: true, requiresAuth: true } },
    { path: '/:pathMatch(.*)*', name: 'not-found', component: NotFoundView,
      meta: { title: '页面不存在', standalone: true, requiresAuth: false } },
  ],
})

export interface AuthGuardDependencies {
  session: () => Promise<PlatformSession>
  grant: () => Promise<string>
  setActor: (userId: string | null) => void
  externalUrl: (query: Record<string, unknown>, hash: string) => string | null
  navigateExternal: (url: string) => void
  origin: string
}

export function installPlatformAuthGuard(
  target = router,
  dependencies: AuthGuardDependencies = {
    session: getPlatformSession,
    grant: createSceneEditorGrant,
    setActor: setApiActor,
    externalUrl: (query, hash) => sceneEditorExternalUrl(
      import.meta.env.VITE_SCENE_EDITOR_URL as string | undefined, query, hash),
    navigateExternal: url => window.location.assign(url),
    origin: window.location.origin,
  },
): void {
  target.beforeEach(async to => {
    const redirect = safeInternalRedirect(to.query.redirect, dependencies.origin)
    if (to.name === 'login') {
      // Errors sent here from an unavailable auth service or failed one-time
      // SSO exchange must be shown instead of immediately trying that route again.
      if (typeof to.query.authError === 'string') return true
      try {
        const current = await dependencies.session()
        if (current.authenticated) {
          dependencies.setActor(current.user?.id ?? null)
          return redirect
        }
      } catch { /* The login page remains available when Redis/platform is down. */ }
      return true
    }

    let current: PlatformSession
    try {
      current = await dependencies.session()
    } catch (cause) {
      dependencies.setActor(null)
      const sessionExpired = cause instanceof PlatformAuthError && cause.status === 401
      return { name: 'login', query: {
        redirect: safeInternalRedirect(to.fullPath, dependencies.origin),
        ...(!sessionExpired ? { authError: 'auth-unavailable' } : {}),
      } }
    }
    if (!current.authenticated || !current.user?.id) {
      dependencies.setActor(null)
      return { name: 'login', query: { redirect: safeInternalRedirect(to.fullPath, dependencies.origin) } }
    }
    dependencies.setActor(current.user.id)

    if (to.name === 'scenario-editor') {
      const external = dependencies.externalUrl(to.query, to.hash)
      if (external) {
        try {
          const code = await dependencies.grant()
          const targetUrl = new URL(external)
          const fragment = new URLSearchParams()
          fragment.set('sso_code', code)
          if (to.hash) fragment.set('return_hash', to.hash)
          targetUrl.hash = fragment.toString()
          dependencies.navigateExternal(targetUrl.toString())
          return false
        } catch {
          return { name: 'login', query: {
            redirect: safeInternalRedirect(to.fullPath, dependencies.origin), authError: 'sso-unavailable',
          } }
        }
      }
    }
    return true
  })
}

installPlatformAuthGuard()

if (typeof window !== 'undefined') {
  window.addEventListener(PLATFORM_SESSION_EXPIRED_EVENT, event => {
    if (router.currentRoute.value.name === 'login') return
    const detail = (event as CustomEvent<{ redirect?: unknown }>).detail
    void router.replace({ name: 'login', query: {
      redirect: safeInternalRedirect(detail?.redirect, window.location.origin),
    } })
  })
}
