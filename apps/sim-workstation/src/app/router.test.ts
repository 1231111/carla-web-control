/**
 * src/app/router.test.ts — P02 管理平台框架：路由表测试。
 * 覆盖：既有模块路由可达且挂管理布局、/sim-workstation 独立、
 * / 不再重定向到工作站、未知路由 404、面包屑生成、导航定义。
 */
import { describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { router } from '../router'
import AdminLayout from './layout/AdminLayout.vue'
import { ADMIN_NAV_ITEMS, DASHBOARD_NAV, PLATFORM_MODULES, getNavItem, moduleOf, sectionLinks } from './layout/nav'
import { buildBreadcrumbs } from './layout/breadcrumb'

describe('导航定义（nav.ts）', () => {
  it('招标功能分独立路由，路径与路由名唯一', () => {
    expect(ADMIN_NAV_ITEMS.map(i => i.path)).toEqual([
      '/projects', '/scenarios', '/vehicles', '/sensors', '/environments', '/algorithms',
      '/test-plans', '/tasks', '/simulation', '/closed-loop', '/cloud-control', '/evaluation', '/metrics',
      '/evaluation-rules', '/reports', '/data-center', '/resources', '/system', '/requirements',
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
    // P16：7 个管理模块已实现（stageNote 含“已实现”）；P17：报告页（测评）已实现。
    const implemented = ['projects', 'scenarios', 'resource-library', 'algorithms', 'tasks', 'resources', 'system']
    for (const module of implemented) {
      expect(getNavItem(module).stageNote).toContain('已实现')
    }
    expect(getNavItem('reports').stageNote).toContain('P17 测评已实现')
  })

  it('四模块归属唯一，子页只在所属模块内关联', () => {
    expect(PLATFORM_MODULES.map(m => m.title)).toEqual(['虚拟仿真平台', '闭环控制', '虚拟世界编辑', '基础系统'])
    const children = PLATFORM_MODULES.flatMap(m => m.children)
    expect(new Set(children).size).toBe(children.length)
    const mergedLegacy = ['vehicles', 'sensors', 'environments', 'test-plans', 'metrics', 'evaluation-rules']
    for (const item of ADMIN_NAV_ITEMS) {
      if (!mergedLegacy.includes(item.name)) expect(moduleOf(item.module).children).toContain(item.name)
    }
    expect(children.length).toBe(16)
    expect(moduleOf('dashboard').id).toBe('simulation')
    expect(moduleOf('algorithms').id).toBe('closed-loop')
    expect(moduleOf('cloud-control').id).toBe('closed-loop')
    expect(moduleOf('scenarios').id).toBe('editor')
    expect(moduleOf('scenario-editor').id).toBe('editor')
    expect(moduleOf('tasks').id).toBe('foundation')
    expect(moduleOf('reports').id).toBe('foundation')
    expect(moduleOf('system').id).toBe('foundation')
    expect(sectionLinks('cloud-control').map(i => i.name)).toEqual(['closed-loop', 'cloud-control', 'algorithms'])
    expect(sectionLinks('scenarios').map(i => i.name)).toEqual(['scenarios', 'scenario-editor'])
    expect(sectionLinks('tasks').map(i => i.name)).toContain('projects')
    expect(sectionLinks('vehicles').map(i => i.name)).toEqual(['dashboard', 'simulation', 'resource-library'])
  })

  it('实时视口与车辆运行控制各落自己的页面，不借道独立工作站', async () => {
    const history = createRouter({ history: createMemoryHistory(), routes: router.options.routes })
    await history.push('/closed-loop?runId=original#controls')
    expect(history.currentRoute.value.path).toBe('/closed-loop')
    expect(history.currentRoute.value.query).toEqual({ runId: 'original' })
    expect(history.currentRoute.value.hash).toBe('#controls')
    await history.push('/simulation?view=lidar#frame')
    expect(history.currentRoute.value.fullPath).toBe('/simulation?view=lidar#frame')
    await history.push('/vehicles')
    expect(history.currentRoute.value.fullPath).toBe('/resource-library?tab=vehicle')
    await history.push('/test-plans')
    expect(history.currentRoute.value.fullPath).toBe('/tasks?tab=plans')
    await history.push('/metrics')
    expect(history.currentRoute.value.fullPath).toBe('/evaluation?tab=metrics')
  })

  it('工作台定义存在', () => {
    expect(DASHBOARD_NAV.path).toBe('/')
    expect(DASHBOARD_NAV.name).toBe('dashboard')
  })
})

describe('路由表', () => {
  it('/ 解析为工作台，不重定向到工作站', () => {
    const route = router.resolve('/')
    expect(route.name).toBe('dashboard')
    expect(route.redirectedFrom).toBeUndefined()
    expect(route.path).toBe('/')
  })

  it('既有模块路由均可达，且挂管理布局', () => {
    const mergedLegacy = ['vehicles', 'sensors', 'environments', 'test-plans', 'metrics', 'evaluation-rules']
    for (const item of ADMIN_NAV_ITEMS) {
      const route = router.resolve(item.path)
      if (mergedLegacy.includes(item.name)) continue // legacy URLs redirect to merged parent tab
      expect(route.name).toBe(item.name)
      expect(route.meta.title).toBe(item.title)
      expect(route.meta.module).toBe(item.module)
      expect(route.meta.requiresAuth).toBe(false)
      // 挂管理布局：matched 首项即 AdminLayout 父路由。
      expect(route.matched.length).toBe(2)
      expect(route.matched[0].components?.default).toBe(AdminLayout)
    }
  })

  it('/sim-workstation 独立：不挂管理布局、无管理侧栏路由层级', () => {
    const route = router.resolve('/sim-workstation')
    expect(route.name).toBe('sim-workstation')
    expect(route.meta.standalone).toBe(true)
    expect(route.matched).toHaveLength(1)
    expect(route.matched[0].path).toBe('/sim-workstation')
    expect(route.matched[0].components?.default).toBeTypeOf('function')
  })

  it('未知路由走 404 页（独立路由）', () => {
    const route = router.resolve('/no-such-page-xyz')
    expect(route.name).toBe('not-found')
    expect(route.meta.standalone).toBe(true)
    expect(route.matched).toHaveLength(1)
  })

  it('演示 Run 旧入口已移除，保留 CARLA 运行和场景草稿', () => {
    expect(router.resolve('/demo-run-control').name).toBe('not-found')
    expect(router.resolve('/closed-loop').name).toBe('closed-loop')
    expect(router.resolve('/scenario-editor').name).toBe('scenario-editor')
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
