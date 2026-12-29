/**
 * src/app/router.test.ts — 产品导航按测试流程组织：一个仿真工作站包全部，
 * 旧仿真窗口/档案页重定向到合并后的入口，旧书签不丢。
 */
import { describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { router } from '../router'
import AdminLayout from './layout/AdminLayout.vue'
import { ADMIN_NAV_ITEMS, DASHBOARD_NAV, PLATFORM_MODULES, getNavItem, menuParent, moduleOf, pageDestination, sectionDestination } from './layout/nav'
import { buildBreadcrumbs } from './layout/breadcrumb'

describe('导航定义（nav.ts）', () => {
  it('菜单只剩流程入口，路径与路由名唯一', () => {
    expect(ADMIN_NAV_ITEMS.map(i => i.path)).toEqual([
      '/scene-assets', '/algorithms', '/tasks', '/projects', '/cloud-control', '/reports', '/data-center',
      '/business-loop',
      '/resources', '/system', '/requirements',
    ])
    const paths = ADMIN_NAV_ITEMS.map((i) => i.path)
    const names = ADMIN_NAV_ITEMS.map((i) => i.name)
    expect(new Set(paths).size).toBe(ADMIN_NAV_ITEMS.length)
    expect(new Set(names).size).toBe(ADMIN_NAV_ITEMS.length)
    for (const item of ADMIN_NAV_ITEMS) {
      expect(item.title.length).toBeGreaterThan(0)
      expect(item.description.length).toBeGreaterThan(0)
      expect(item.stageNote.length).toBeGreaterThan(0)
      expect(getNavItem(item.module)).toBe(item)
    }
    const implemented = ['projects', 'scenarios', 'resource-library', 'tasks', 'resources', 'system']
    for (const module of implemented) {
      expect(getNavItem(module).stageNote).toContain('已实现')
    }
    expect(getNavItem('reports').stageNote).toContain('P17 测评已实现')
  })

  it('按测试流程分组，旧页归到合并后的入口', () => {
    expect(PLATFORM_MODULES.map(m => m.title)).toEqual(['场景与资产中心', '被测对象中心', '测试编排与运行中心', '云控协同中心', '测评与质量闭环中心', '平台治理中心'])
    const children = PLATFORM_MODULES.flatMap(m => m.children)
    expect(new Set(children).size).toBe(children.length)
    // 六中心先统一入口归属，阶段一只迁移场景与资源业务。
    expect(children).toEqual(['scene-assets', 'algorithms',
      'dashboard', 'tasks', 'projects', 'cloud-control', 'reports', 'data-center', 'business-loop',
      'resources', 'system', 'requirements'])
    expect(moduleOf('dashboard').id).toBe('run')
    expect(moduleOf('simulation').id).toBe('run')
    expect(moduleOf('closed-loop').id).toBe('run')
    expect(moduleOf('algorithms').id).toBe('algorithms')
    expect(moduleOf('cloud-control').id).toBe('cloud')
    expect(moduleOf('service-cloud').id).toBe('cloud')
    expect(moduleOf('projects').id).toBe('run')
    expect(moduleOf('test-plans').id).toBe('run')
    expect(moduleOf('scenarios').id).toBe('prepare')
    expect(moduleOf('scenario-editor').id).toBe('prepare')
    expect(moduleOf('resource-library').id).toBe('prepare')
    expect(menuParent('scenarios')).toBe('scene-assets')
    expect(menuParent('vehicles')).toBe('scene-assets')
    expect(moduleOf('tasks').id).toBe('run')
    expect(moduleOf('evaluation').id).toBe('results')
    expect(moduleOf('system').id).toBe('system')
    expect(menuParent('simulation')).toBe('dashboard')
    expect(menuParent('closed-loop')).toBe('dashboard')
    expect(menuParent('algorithms')).toBe('algorithms')
    expect(menuParent('evaluation')).toBe('reports')
  })

})

describe('兼容入口', () => {
  it('废弃页面及其管理子路由已删除，不留重定向壳', async () => {
    const history = createRouter({ history: createMemoryHistory(), routes: router.options.routes })
    for (const path of ['/scenarios', '/resource-library', '/vehicles', '/sensors', '/environments',
      '/simulation', '/closed-loop', '/sim-workstation', '/test-plans', '/evaluation', '/metrics',
      '/evaluation-rules', '/scenario-editor/legacy', '/scene-assets/scenarios/manage', '/scene-assets/resources/manage']) {
      const resolved = router.resolve(path)
      expect(resolved.name, path).toBe('not-found')
      await history.push(path + '?select=original#old')
      expect(history.currentRoute.value.path, path).toBe(path)
      expect(history.currentRoute.value.redirectedFrom, path).toBeUndefined()
    }
  })
  it('历史功能语义和证据pagePath指向真实新入口，不重新启用废弃路由', () => {
    expect(sectionDestination('scenarios', undefined)).toEqual({ path: '/scene-assets', query: { source: 'scenario' } })
    expect(pageDestination('/vehicles?select=original&version=2&source=scenario&kind=sensor#versions'))
      .toBe('/scene-assets?select=original&version=2&source=resource&kind=vehicle#versions')
    expect(pageDestination('/resource-library?select=r-1')).toBe('/scene-assets?select=r-1&source=resource')
    expect(pageDestination('/scenarios?select=s-1')).toBe('/scene-assets?select=s-1&source=scenario')
    expect(pageDestination('/closed-loop?runId=r-1')).toBe('/?runId=r-1&panel=control')
    expect(pageDestination('/test-plans?projectId=p-1')).toBe('/tasks?projectId=p-1&tab=plans')
    expect(pageDestination('/evaluation?runId=r-1')).toBe('/reports?runId=r-1&tab=results')
    expect(pageDestination('/metrics')).toBe('/reports?tab=metrics')
    expect(pageDestination('/evaluation-rules')).toBe('/reports?tab=rules')
    expect(pageDestination('/tasks?tab=plans#current')).toBe('/tasks?tab=plans#current')
    expect(pageDestination('https://external.example')).toBe('https://external.example')
  })
  it('工作台定义存在', () => {
    expect(DASHBOARD_NAV.path).toBe('/')
    expect(DASHBOARD_NAV.name).toBe('dashboard')
  })
})

describe('路由表', () => {
  it('/algorithms保留对象中心URL并复用六类登记体检组件，完整考试仍走/ai-exam', () => {
    const objectRoute = router.getRoutes().find(route => route.name === 'algorithms')!
    const examRoute = router.getRoutes().find(route => route.name === 'ai-exam')!
    expect(objectRoute.components?.default).toBe(examRoute.components?.default)
    expect(objectRoute.props.default).toEqual({ objectCenter: true })
    expect(router.resolve('/algorithms').path).toBe('/algorithms')
    expect(router.resolve('/algorithms').meta.title).toBe('被测对象')
    expect(getNavItem('algorithms').title).toBe('被测对象')
  })

  it('/ 解析为仿真工作站', () => {
    const route = router.resolve('/')
    expect(route.name).toBe('dashboard')
    expect(route.redirectedFrom).toBeUndefined()
    expect(route.path).toBe('/')
  })

  it('菜单路由均可达，且挂管理布局', () => {
    for (const item of ADMIN_NAV_ITEMS) {
      const route = router.resolve(item.path)
      expect(route.name).toBe(item.name)
      expect(route.meta.title).toBe(item.title)
      expect(route.meta.module).toBe(item.module)
      expect(route.meta.requiresAuth).toBe(true)
      expect(route.matched.length).toBe(2)
      expect(route.matched[0].components?.default).toBe(AdminLayout)
    }
    expect(router.resolve('/scene-assets').name).toBe('scene-assets')
  })

  it('/scenario-editor 独立编辑页保留', () => {
    const route = router.resolve('/scenario-editor')
    expect(route.name).toBe('scenario-editor')
    expect(route.meta.standalone).toBe(true)
    expect(route.matched).toHaveLength(1)
  })

  it('/login 是不受保护的独立入口', () => {
    const route = router.resolve('/login?redirect=%2Fscenarios')
    expect(route.name).toBe('login')
    expect(route.meta.requiresAuth).toBe(false)
    expect(route.meta.standalone).toBe(true)
  })

  it('未知路由走 404 页（独立路由）', () => {
    const route = router.resolve('/no-such-page-xyz')
    expect(route.name).toBe('not-found')
    expect(route.meta.standalone).toBe(true)
    expect(route.matched).toHaveLength(1)
  })

  it('演示 Run 旧入口不再注册', () => {
    expect(router.resolve('/demo-run-control').name).toBe('not-found')
  })
})

describe('面包屑生成（breadcrumb.ts）', () => {
  it('/projects → 工作台 / 项目', () => {
    const crumbs = buildBreadcrumbs(router.resolve('/projects').matched)
    expect(crumbs).toEqual([
      { title: '仿真工作站', path: '/' },
      { title: '项目', path: '/projects' },
    ])
  })

  it('/ 本身只有工作台一项', () => {
    const crumbs = buildBreadcrumbs(router.resolve('/').matched)
    expect(crumbs).toEqual([{ title: '仿真工作站', path: '/' }])
  })

  it('空 matched 回落到工作台，不崩溃', () => {
    expect(buildBreadcrumbs([])).toEqual([{ title: '仿真工作站', path: '/' }])
  })
})
