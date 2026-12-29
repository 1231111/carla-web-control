/**
 * src/app/layout/layout.test.ts — P02 管理平台框架：布局组件测试。
 * 覆盖：Header/Sidebar/Breadcrumb/PageContainer/StatusBar/AdminLayout、
 * ModulePlaceholder、app store。fetch 一律打桩（在线/离线两路）。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import type { Component } from 'vue'
import { nextTick } from 'vue'
import { router } from '../../router'
import { useAppStore } from '../stores/app'
import AdminHeader from './AdminHeader.vue'
import AdminSidebar from './AdminSidebar.vue'
import AdminBreadcrumb from './AdminBreadcrumb.vue'
import AdminPageContainer from './AdminPageContainer.vue'
import AdminStatusBar from './AdminStatusBar.vue'
import AdminLayout from './AdminLayout.vue'
import ModulePlaceholder from './ModulePlaceholder.vue'
import { PLATFORM_MODULES, getNavItem } from './nav'
import { clearPlatformToken, setPlatformToken } from '../platformAuth'

vi.mock('../../modules/live-engine/stores/liveEngine', () => ({ useLiveEngineStore: () => ({ status: null, sensorFeed: null, lastError: '', statusReceivedAtMs: 0, acquire: vi.fn(() => vi.fn()), release: vi.fn(), refresh: vi.fn(async () => {}) }) }))

beforeEach(() => {
  setPlatformToken('T'.repeat(43))
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ code: 0, data: {
    valid: true, user: { id: 'admin', name: '管理员', role: 'admin' },
    expiresAt: '2027-01-07T00:00:00Z', expiresInSeconds: 15 * 24 * 60 * 60,
  } }), { status: 200, headers: { 'Content-Type': 'application/json' } })))
})

function onlineFetch() {
  return vi.fn(async (input: RequestInfo | URL) => {
    if (String(input).includes('/api/v1/auth/verify')) return new Response(JSON.stringify({ code: 0, data: {
      valid: true, user: { id: 'admin', name: '管理员', role: 'admin' },
      expiresAt: '2027-01-07T00:00:00Z', expiresInSeconds: 15 * 24 * 60 * 60,
    } }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    return {
    ok: true,
    json: async () => ({
      code: 0,
      message: 'success',
      data: {
        connected: false,
        adapter: 'demo',
        engine: 'DemoAdapter',
        status: 'idle',
        capabilities: {},
        run: null,
      },
    }),
  } as Response
  })
}

function offlineFetch() {
  return vi.fn(async () => {
    throw new Error('fetch failed')
  })
}

function mountWithPlugins(component: Component, options: Parameters<typeof mount>[1] = {}) {
  return mount(component, {
    global: { plugins: [createPinia(), router, ElementPlus] },
    ...options,
  })
}

afterEach(() => {
  clearPlatformToken()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('app store（src/app/stores/app.ts）', () => {
  it('侧栏折叠切换', () => {
    setActivePinia(createPinia())
    const store = useAppStore()
    expect(store.sidebarCollapsed).toBe(false)
    store.toggleSidebar()
    expect(store.sidebarCollapsed).toBe(true)
    store.setSidebarCollapsed(false)
    expect(store.sidebarCollapsed).toBe(false)
  })
})

describe('AdminHeader', () => {
  it('默认只显示精简操作、页面上下文和引擎徽标，折叠开关切换 store', async () => {
    await router.push('/')
    const wrapper = mountWithPlugins(AdminHeader)
    expect(wrapper.find('input[type=search]').exists()).toBe(false)
    // 一体化画布：首页无标题横条，顶栏只留悬浮小字控件
    expect(wrapper.find('header').exists()).toBe(false)
    expect(wrapper.find('[data-testid="workspace-tools"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="live-engine-connection"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="open-workstation"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="user-area"]').attributes('aria-expanded')).toBe('false')
    const toggle = wrapper.find('[data-testid="sidebar-toggle"]')
    expect(toggle.attributes('aria-label')).toContain('收起侧栏')
    await toggle.trigger('click')
    expect(useAppStore().sidebarCollapsed).toBe(true)
    expect(wrapper.find('[data-testid="sidebar-toggle"]').attributes('aria-label')).toContain('展开侧栏')
    await router.push('/scene-assets?source=scenario')
    await nextTick()
    expect(wrapper.find('[data-testid="admin-breadcrumb"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('头像菜单展示已登录身份及系统页面，点击空白或 Esc 关闭，显示快捷键作用范围', async () => {
    await router.push('/')
    const wrapper = mountWithPlugins(AdminHeader, { attachTo: document.body })
    const avatar = wrapper.get('[data-testid="user-area"]')
    await avatar.trigger('click')
    expect(wrapper.get('#account-menu').text()).toContain('admin')
    expect(wrapper.findAll('#account-menu a')).toHaveLength(0)
    expect(wrapper.get('#account-menu').text()).toContain('左侧平台治理中心')
    await wrapper.get('[data-testid="header-shortcuts-toggle"]').trigger('click')
    expect(wrapper.findAll('#header-shortcuts kbd').map(key => key.text())).toEqual(['/', 'F', 'R', '?', 'Esc'])
    expect(wrapper.get('#header-shortcuts').text()).toContain('仅在仿真工作台')
    document.body.click()
    await nextTick()
    expect(wrapper.find('#account-menu').exists()).toBe(false)
    await wrapper.trigger('keydown', { key: '?' })
    expect(wrapper.find('#header-shortcuts').exists()).toBe(true)
    await avatar.trigger('keydown', { key: 'Escape' })
    expect(wrapper.find('#account-menu').exists()).toBe(false)
    expect(document.activeElement).toBe(avatar.element)
    wrapper.unmount()
  })
})

describe('画布账户与搜索', () => {
  it('身份切换后按真实用户及角色显示，找不到身份时保留待核验标记', async () => {
    const { useSystemStore } = await import('../../modules/system/stores/system')
    const wrapper = mountWithPlugins(AdminHeader)
    const system = useSystemStore()
    system.users = [{ id: 'test-viewer', name: '观测员', role: 'viewer', createdAt: '', updatedAt: '' }]
    system.actorId = 'test-viewer'
    await nextTick()
    const avatar = wrapper.get('[data-testid="user-area"]')
    await avatar.trigger('click')
    expect(avatar.text()).toBe('观')
    expect(wrapper.get('#account-menu').text()).toContain('观测员')
    expect(wrapper.get('#account-menu').text()).toContain('只读')
    system.actorId = 'unknown-user'
    await nextTick()
    await avatar.trigger('click')
    expect(wrapper.get('#account-menu').text()).toContain('身份信息待核验')
    expect(wrapper.get('#account-menu').text()).not.toContain('本地权限模式')
    wrapper.unmount()
  })

  it('按 / 或点击搜索按钮展开并聚焦搜索，输入中不抢快捷键，Esc 收起并恢复焦点', async () => {
    await router.push('/')
    const wrapper = mountWithPlugins(AdminHeader, { attachTo: document.body })
    const opener = wrapper.get('[data-testid="search-toggle"]')
    await wrapper.trigger('keydown', { key: '/', ctrlKey: true })
    expect(wrapper.find('input[type=search]').exists()).toBe(false)
    await wrapper.trigger('keydown', { key: '/' })
    await nextTick()
    const search = wrapper.get('input[type=search]')
    expect(document.activeElement).toBe(search.element)
    expect(search.attributes('aria-expanded')).toBe('true')
    await search.trigger('keydown', { key: '?' })
    expect(wrapper.find('#account-menu').exists()).toBe(false)
    await search.trigger('keydown', { key: 'Escape' })
    expect(wrapper.find('input[type=search]').exists()).toBe(false)
    expect(document.activeElement).toBe(opener.element)
    await opener.trigger('click')
    await nextTick()
    expect(wrapper.find('input[type=search]').exists()).toBe(true)
    document.body.click()
    await nextTick()
    expect(wrapper.find('input[type=search]').exists()).toBe(false)
    wrapper.unmount()
  })
})

describe('AdminSidebar', () => {
  it('按六中心导航，项目归入编排运行并高亮，各组可展开访问', async () => {
    vi.stubGlobal('fetch', onlineFetch())
    await router.push('/projects')
    await router.isReady()
    const wrapper = mountWithPlugins(AdminSidebar)
    expect(wrapper.findAll('.module header strong').map(n => n.text()))
      .toEqual(PLATFORM_MODULES.map(module => module.title))
    for (const mod of PLATFORM_MODULES) {
      expect(wrapper.find(`[data-testid="module-${mod.id}"]`).exists()).toBe(true)
      const toggle = wrapper.get(`[data-testid="module-toggle-${mod.id}"]`)
      if (toggle.attributes('aria-expanded') === 'false') await toggle.trigger('click')
      for (const name of mod.children) {
        expect(wrapper.find(`[data-testid="nav-${name}"]`).text()).toContain(getNavItem(name).title)
      }
    }
    const active = wrapper.find('[data-testid="nav-projects"]')
    expect(active.classes()).toContain('active')
    expect(active.attributes('aria-current')).toBe('page')
    expect(wrapper.find('[data-testid="module-run"]').classes()).toContain('active')
    wrapper.unmount()
  })

  it('折叠后加 collapsed 类', async () => {
    vi.stubGlobal('fetch', onlineFetch())
    await router.push('/')
    const wrapper = mountWithPlugins(AdminSidebar)
    expect(wrapper.classes()).not.toContain('collapsed')
    useAppStore().setSidebarCollapsed(true)
    await nextTick()
    expect(wrapper.classes()).toContain('collapsed')
    wrapper.unmount()
  })
})

describe('AdminBreadcrumb', () => {
  it('/scene-assets 显示场景与资产中心上下文', async () => {
    await router.push('/scene-assets?source=scenario')
    await router.isReady()
    const wrapper = mountWithPlugins(AdminBreadcrumb)
    expect(wrapper.text()).toContain('场景与资产中心')
    expect(wrapper.text()).toContain('场景与资产')
    wrapper.unmount()
  })
})

describe('AdminPageContainer', () => {
  it('标题、副标题、插槽内容渲染', () => {
    const wrapper = mountWithPlugins(AdminPageContainer, {
      props: { title: '项目', subtitle: '副标题' },
      slots: { default: '内容区' },
    })
    expect(wrapper.find('.page-title').text()).toBe('项目')
    expect(wrapper.text()).toContain('副标题')
    expect(wrapper.text()).toContain('内容区')
    wrapper.unmount()
  })

  it('不渲染与左侧菜单重复的同组页签条', async () => {
    await router.push('/data-center')
    await router.isReady()
    const wrapper = mountWithPlugins(AdminPageContainer, {
      props: { title: '数据中心' },
      slots: { default: '内容区' },
    })
    expect(wrapper.find('nav').exists()).toBe(false)
    for (const path of ['/projects', '/data-center', '/resources', '/system', '/requirements']) {
      expect(wrapper.find(`a[href="${path}"]`).exists()).toBe(false)
    }
    wrapper.unmount()
  })
})

describe('AdminStatusBar', () => {
  it('后端在线：显示引擎/适配器/状态', async () => {
    vi.stubGlobal('fetch', onlineFetch())
    const wrapper = mountWithPlugins(AdminStatusBar)
    expect(wrapper.find('[data-testid="backend-checking"]').exists()).toBe(true)
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('[data-testid="backend-online"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('管理服务在线')
    expect(wrapper.text()).not.toContain('DemoAdapter')
    wrapper.unmount()
  })

  it('后端不可达：明确显示离线，不假装在线', async () => {
    vi.stubGlobal('fetch', offlineFetch())
    const wrapper = mountWithPlugins(AdminStatusBar)
    await flushPromises()
    await flushPromises()
    expect(wrapper.find('[data-testid="backend-offline"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('后端离线')
    expect(wrapper.text()).toContain('后端不可达')
    expect(wrapper.find('[data-testid="backend-online"]').exists()).toBe(false)
    wrapper.unmount()
  })
})

describe('AdminLayout', () => {
  it('Header/Sidebar/Breadcrumb/状态区齐全；真实页（报告）渲染测评业务，不再是占位页', async () => {
    vi.stubGlobal('fetch', onlineFetch())
    await router.push('/reports')
    await router.isReady()
    const wrapper = mountWithPlugins(AdminLayout)
    await flushPromises()
    expect(wrapper.find('[data-testid="workspace-tools"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="admin-sidebar"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="admin-breadcrumb"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="admin-status-bar"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('测评')
    expect(wrapper.text()).toContain('尚未测评')
    wrapper.unmount()

    // P16：/tasks 不再是占位页——打桩后端返回空列表时显示真实空态，不崩溃。
    await router.push('/tasks')
    await router.isReady()
    const tasksWrapper = mountWithPlugins(AdminLayout)
    await flushPromises()
    await flushPromises()
    expect(tasksWrapper.text()).toContain('测试任务')
    expect(tasksWrapper.text()).toContain('暂无测试任务')
    expect(tasksWrapper.text()).not.toContain('模块未接入')
    tasksWrapper.unmount()
  })
})

describe('ModulePlaceholder', () => {
  it('标题、说明、未接入标识、实现阶段说明齐全', () => {
    const wrapper = mountWithPlugins(ModulePlaceholder, {
      props: {
        title: '项目',
        description: '项目的创建、编辑、归档。',
        stageNote: '待 P16 管理业务实现',
      },
    })
    expect(wrapper.text()).toContain('项目')
    expect(wrapper.text()).toContain('项目的创建、编辑、归档。')
    expect(wrapper.find('[data-testid="module-not-connected"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('待 P16 管理业务实现')
    wrapper.unmount()
  })
})
