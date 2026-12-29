import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import AdminHeader from './AdminHeader.vue'
import { clearPlatformToken, getPlatformToken, setPlatformToken } from '../platformAuth'

vi.mock('../../modules/live-engine/stores/liveEngine', () => ({
  useLiveEngineStore: () => ({
    status: null, sensorFeed: null, statusReceivedAtMs: 0, wsState: 'closed',
    acquire: vi.fn(() => vi.fn()),
  }),
}))

beforeEach(() => {
  setPlatformToken('T'.repeat(43))
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ code: 0, data: {} }), {
    headers: { 'Content-Type': 'application/json' },
  })))
})

afterEach(() => {
  clearPlatformToken()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

async function tools() {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/', name: 'dashboard', component: { template: '<div />' } },
    { path: '/login', name: 'login', component: { template: '<div />' } },
  ] })
  await router.push('/')
  const wrapper = mount(AdminHeader, { attachTo: document.body,
    global: { plugins: [createPinia(), router] } })
  return { wrapper, router }
}

describe('画布公共工具的既有行为', () => {
  it('声音默认关闭，搜索可键盘打开并在退出时归还焦点', async () => {
    const { wrapper } = await tools()
    expect(wrapper.find('header').exists()).toBe(false)
    expect(wrapper.get('[data-testid="workspace-tools"]').attributes('aria-label')).toBe('画布公共工具')
    expect(wrapper.get('[data-testid="sound-toggle"]').attributes('aria-pressed')).toBe('false')
    await wrapper.get('[data-testid="search-toggle"]').trigger('click')
    expect(wrapper.find('input[type=search]').exists()).toBe(true)
    await wrapper.get('input[type=search]').trigger('keydown', { key: 'Escape' })
    expect(wrapper.find('input[type=search]').exists()).toBe(false)
    expect(document.activeElement).toBe(wrapper.get('[data-testid="search-toggle"]').element)
    wrapper.unmount()
  })

  it('退出继续撤销平台会话，清理身份并进入正常登录页', async () => {
    const { wrapper, router } = await tools()
    await wrapper.get('[data-testid="user-area"]').trigger('click')
    await wrapper.get('[data-testid="platform-logout"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('login')
    expect(vi.mocked(fetch).mock.calls.some(([url, init]) =>
      String(url).includes('/api/v1/auth/session') && init?.method === 'DELETE')).toBe(true)
    expect(getPlatformToken()).toBeNull()
    wrapper.unmount()
  })
})
