/**
 * src/app/router.test.ts — 产品导航按测试流程组织：一个仿真工作站包全部，
 * 旧仿真窗口/档案页重定向到合并后的入口，旧书签不丢。
 */
import { describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { router } from '../router'
import AdminLayout from './layout/AdminLayout.vue'
import { ADMIN_NAV_ITEMS, DASHBOARD_NAV, PLATFORM_MODULES, getNavItem, menuParent, moduleOf } from './layout/nav'
import { buildBreadcrumbs } from './layout/breadcrumb'

describe('导航定义（nav.ts）', () => {
  it('菜单只剩流程入口，路径与路由名唯一', () => {
    expect(ADMIN_NAV_ITEMS.map(i => i.path)).toEqual([
      '/scenarios', '/algorithms', '/cloud-control', '/tasks', '/reports', '/data-center',
      '/business-loop',
      '/projects', '/resources', '/system', '/requirements',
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
    expect(PLATFORM_MODULES.map(m => m.title)).toEqual(['准备考题', '接入考生', '配置考场', '开始测试', '查看成绩', '平台管理'])
    const children = PLATFORM_MODULES.flatMap(m => m.children)
    expect(new Set(children).size).toBe(children.length)
    // 闭环六段：准备考题/接入考生/配置考场/开始测试/查看成绩/平台管理 = 14 项。
    expect(children).toEqual(['scenarios', 'scenario-editor', 'algorithms', 'cloud-control',
      'resource-library', 'dashboard', 'tasks', 'reports', 'data-center', 'business-loop',
      'projects', 'resources', 'system', 'requirements'])
    expect(moduleOf('dashboard').id).toBe('run')
    expect(moduleOf('simulation').id).toBe('run')
    expect(moduleOf('closed-loop').id).toBe('run')
    expect(moduleOf('algorithms').id).toBe('algorithms')
    expect(moduleOf('cloud-control').id).toBe('algorithms')
    expect(moduleOf('scenarios').id).toBe('prepare')
    expect(moduleOf('scenario-editor').id).toBe('prepare')
    expect(moduleOf('tasks').id).toBe('run')
    expect(moduleOf('evaluation').id).toBe('results')
    expect(moduleOf('system').id).toBe('system')
    expect(menuParent('simulation')).toBe('dashboard')
    expect(menuParent('closed-loop')).toBe('dashboard')
    expect(menuParent('algorithms')).toBe('algorithms')
    expect(menuParent('evaluation')).toBe('reports')
  })

  it('旧仿真窗口与档案页重定向到合并入口，查询与锚点保留', async () => {
    const history = createRouter({ history: createMemoryHistory(), routes: router.options.routes })
    await history.push('/closed-loop?runId=original#controls')
    expect(history.currentRoute.value.path).toBe('/')
    expect(history.currentRoute.value.query).toEqual({ runId: 'original', panel: 'control' })
    expect(history.currentRoute.value.hash).toBe('#controls')
    await history.push('/simulation?view=lidar#frame')
    expect(history.currentRoute.value.path).toBe('/')
    expect(history.currentRoute.value.query).toEqual({ view: 'lidar', panel: 'monitor' })
    expect(history.currentRoute.value.hash).toBe('#frame')
    await history.push('/sim-workstation?panel=control')
    expect(history.currentRoute.value.fullPath).toBe('/?panel=control')
    await history.push('/vehicles')
    expect(history.currentRoute.value.fullPath).toBe('/resource-library?tab=vehicle')
    await history.push('/algorithms?select=alg-1')
    expect(history.currentRoute.value.fullPath).toBe('/algorithms?select=alg-1')
    await history.push('/test-plans')
    expect(history.currentRoute.value.fullPath).toBe('/tasks?tab=plans')
    await history.push('/evaluation?runId=run-1')
    expect(history.currentRoute.value.fullPath).toBe('/reports?runId=run-1&tab=results')
    await history.push('/metrics')
    expect(history.currentRoute.value.fullPath).toBe('/reports?tab=metrics')
    await history.push('/evaluation-rules')
    expect(history.currentRoute.value.fullPath).toBe('/reports?tab=rules')
  })

  it('工作台定义存在', () => {
    expect(DASHBOARD_NAV.path).toBe('/')
    expect(DASHBOARD_NAV.name).toBe('dashboard')
  })
})

describe('路由表', () => {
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
    expect(router.resolve('/resource-library').name).toBe('resource-library')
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

  it('演示 Run 旧入口已移除，旧运行控制重定向到工作站', () => {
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
