/**
 * src/app/layout/layout.test.ts — P02 管理平台框架：布局组件测试。
 * 覆盖：Header/Sidebar/Breadcrumb/PageContainer/StatusBar/AdminLayout、
 * ModulePlaceholder、app store。fetch 一律打桩（在线/离线两路）。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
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
import { ADMIN_NAV_ITEMS } from './nav'

vi.mock('../../modules/live-engine/stores/liveEngine', () => ({ useLiveEngineStore: () => ({ status: null, sensorFeed: null, lastError: '', statusReceivedAtMs: 0, acquire: vi.fn(() => vi.fn()), release: vi.fn(), refresh: vi.fn(async () => {}) }) }))

function onlineFetch() {
  return vi.fn(async () => ({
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
  }))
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
  it('平台名、上下文占位、用户占位、工作站入口齐全；折叠开关切换 store', async () => {
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null)
    const wrapper = mountWithPlugins(AdminHeader)
    expect(wrapper.text()).toContain('AW-HIL')
    expect(wrapper.find('[data-testid="header-context"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('本地权限模式')
    const toggle = wrapper.find('[data-testid="sidebar-toggle"]')
    expect(toggle.text()).toContain('收起侧栏')
    await toggle.trigger('click')
    expect(useAppStore().sidebarCollapsed).toBe(true)
    expect(wrapper.find('[data-testid="sidebar-toggle"]').text()).toContain('展开侧栏')
    await wrapper.find('[data-testid="open-workstation"]').trigger('click')
    expect(openSpy).toHaveBeenCalledWith('/sim-workstation', '_blank', 'noopener')
    openSpy.mockRestore()
    wrapper.unmount()
  })
})

describe('AdminSidebar', () => {
  it('8 个模块导航 + 管理首页齐全；当前路由高亮', async () => {
    await router.push('/projects')
    await router.isReady()
    const wrapper = mountWithPlugins(AdminSidebar)
    expect(wrapper.find('[data-testid="nav-dashboard"]').text()).toContain('管理首页')
    for (const item of ADMIN_NAV_ITEMS) {
      expect(wrapper.find(`[data-testid="nav-${item.name}"]`).text()).toContain(item.title)
    }
    const active = wrapper.find('[data-testid="nav-projects"]')
    expect(active.classes()).toContain('router-link-active')
    expect(active.attributes('aria-current')).toBe('page')
    wrapper.unmount()
  })

  it('折叠后加 collapsed 类', async () => {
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
  it('/scenarios 显示 管理首页 / 场景库', async () => {
    await router.push('/scenarios')
    await router.isReady()
    const wrapper = mountWithPlugins(AdminBreadcrumb)
    expect(wrapper.text()).toContain('管理首页')
    expect(wrapper.text()).toContain('场景库')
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
    expect(wrapper.find('[data-testid="admin-header"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="admin-sidebar"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="admin-breadcrumb"]').exists()).toBe(true)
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
