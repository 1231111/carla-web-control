/**
 * src/app/router.test.ts — P02 管理平台框架：路由表测试。
 * 覆盖：既有模块路由可达且挂管理布局、/sim-workstation 独立、
 * / 不再重定向到工作站、未知路由 404、面包屑生成、导航定义。
 */
import { describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { router } from '../router'
import AdminLayout from './layout/AdminLayout.vue'
import { ADMIN_NAV_ITEMS, DASHBOARD_NAV, PRIMARY_NAV, activeEntry, getNavItem, sectionLinks } from './layout/nav'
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

  it('资源和测评子页使用关联入口，系统管理仅从头像菜单进入', () => {
    expect(sectionLinks('scenarios').map(item => item.name)).toEqual(['scenarios', 'vehicles', 'sensors', 'environments', 'resources'])
    expect(sectionLinks('cloud-control').map(item => item.name)).toEqual(['algorithms', 'cloud-control'])
    expect(sectionLinks('tasks').map(item => item.name)).toEqual(['tasks', 'test-plans'])
    expect(sectionLinks('reports').map(item => item.name)).toContain('requirements')
    expect(sectionLinks('metrics').map(item => item.name)).not.toContain('data-center')
    expect(sectionLinks('reports').map(item => item.name)).toContain('data-center')
    expect(ADMIN_NAV_ITEMS.flatMap(item => sectionLinks(item.name)).some(link => link.path === '/system')).toBe(false)
  })

  it('五个一级入口唯一，历史链接归属与头像快捷菜单独立', () => {
    expect(PRIMARY_NAV.map(item => item.path)).toEqual(['/', '/tasks', '/scenarios', '/algorithms', '/reports'])
    for (const item of ADMIN_NAV_ITEMS.filter(item => item.name !== 'system')) {
      expect(PRIMARY_NAV.filter(entry => entry.name === activeEntry(item.module))).toHaveLength(1)
      expect(sectionLinks(item.name).some(link => link.name === 'closed-loop')).toBe(false)
    }
    expect(activeEntry('resource-library')).toBe('scenarios')
    expect(activeEntry('cloud-control')).toBe('algorithms')
    expect(activeEntry('requirements')).toBe('reports')
    expect(activeEntry('resources')).toBe('scenarios')
    expect(activeEntry('system')).toBe('system')
  })

  it('旧控制入口进入同一工作站，并保留书签上下文', async () => {
    const history = createRouter({ history: createMemoryHistory(), routes: router.options.routes })
    await history.push('/closed-loop?runId=original#controls')
    expect(history.currentRoute.value.path).toBe('/sim-workstation')
    expect(history.currentRoute.value.query).toEqual({ runId: 'original', panel: 'control' })
    expect(history.currentRoute.value.hash).toBe('#controls')
    await history.push('/simulation?view=lidar#frame')
    expect(history.currentRoute.value.fullPath).toBe('/sim-workstation?view=lidar#frame')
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
    for (const item of ADMIN_NAV_ITEMS) {
      const route = router.resolve(item.path)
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
      { title: '仿真工作台', path: '/' },
      { title: '项目', path: '/projects' },
    ])
  })

  it('/ 本身只有工作台一项', () => {
    const crumbs = buildBreadcrumbs(router.resolve('/').matched)
    expect(crumbs).toEqual([{ title: '仿真工作台', path: '/' }])
  })

  it('空 matched 回落到工作台，不崩溃', () => {
    expect(buildBreadcrumbs([])).toEqual([{ title: '仿真工作台', path: '/' }])
  })
})
