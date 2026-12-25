import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import LoginView from './LoginView.vue'
import { clearPlatformToken, getPlatformToken, PLATFORM_TOKEN_STORAGE_KEY } from '../platformAuth'

const system = vi.hoisted(() => ({
  bindSessionActor: vi.fn(),
  loadUsers: vi.fn(async () => undefined),
}))
vi.mock('../../modules/system/stores/system', () => ({ useSystemStore: () => system }))

function reply(data: unknown, status = 200) {
  return new Response(JSON.stringify({ code: status < 400 ? 0 : status, data }), {
    status, headers: { 'Content-Type': 'application/json' },
  })
}

async function loginForm() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/login', component: LoginView },
      { path: '/ai-exam', component: { template: '<div />' } },
    ],
  })
  await router.push('/login?redirect=%2Fai-exam')
  await router.isReady()
  const wrapper = mount(LoginView, { attachTo: document.body, global: { plugins: [router] } })
  await wrapper.get('#platform-user').setValue('fixture-operator')
  await wrapper.get('#platform-credential').setValue('fixture-password')
  return { wrapper, router }
}

describe('platform login password form', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    clearPlatformToken()
    sessionStorage.clear()
    localStorage.clear()
  })
  afterEach(() => {
    clearPlatformToken()
    vi.unstubAllGlobals()
    document.body.innerHTML = ''
  })

  it('accepts a configured short password and stores only the returned session token', async () => {
    const token = 'T'.repeat(43)
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => reply({
      token, user: { id: 'fixture-operator', name: '测试用户', role: 'operator' },
      expiresAt: 'future', expiresInSeconds: 1_296_000,
    }))
    vi.stubGlobal('fetch', fetcher)
    const { wrapper, router } = await loginForm()
    const password = wrapper.get<HTMLInputElement>('#platform-credential')
    expect(password.element.minLength).toBe(1)
    expect(password.element.maxLength).toBe(128)
    expect(wrapper.get<HTMLFormElement>('form').element.checkValidity()).toBe(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(JSON.parse(String(fetcher.mock.calls[0]?.[1]?.body)))
      .toEqual({ userId: 'fixture-operator', credential: 'fixture-password' })
    expect(password.element.value).toBe('')
    expect(getPlatformToken()).toBe(token)
    expect(sessionStorage.length).toBe(1)
    expect(sessionStorage.getItem(PLATFORM_TOKEN_STORAGE_KEY)).toBe(token)
    expect(localStorage.length).toBe(0)
    expect(system.bindSessionActor).toHaveBeenCalledWith('fixture-operator')
    expect(router.currentRoute.value.path).toBe('/ai-exam')
    wrapper.unmount()
  })

  it.each([
    ['rejected password', null, 401],
    ['invalid short session token', { token: 'short', user: { id: 'fixture-operator' } }, 200],
  ])('keeps login unauthenticated after %s and clears the entered password', async (_name, data, status) => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(data, status)))
    const { wrapper, router } = await loginForm()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get<HTMLInputElement>('#platform-credential').element.value).toBe('')
    expect(wrapper.get('[role="alert"]').text()).not.toContain('fixture-password')
    expect(system.bindSessionActor).not.toHaveBeenCalled()
    expect(getPlatformToken()).toBeNull()
    expect(sessionStorage.length).toBe(0)
    expect(router.currentRoute.value.path).toBe('/login')
    wrapper.unmount()
  })
})
