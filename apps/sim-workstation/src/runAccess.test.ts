import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { api, setApiActor } from './api'
import { fakeAppUser } from './test-helpers'
import { clearPlatformToken, getPlatformToken, setPlatformToken } from './app/platformAuth'
import SystemView from './modules/system/views/SystemView.vue'
import { useSystemStore } from './modules/system/stores/system'

function transport() {
  const send = vi.fn(async (_path: string, _init: RequestInit) =>
    new Response(JSON.stringify({ code: 0, data: {} })))
  vi.stubGlobal('fetch', send)
  return send
}

afterEach(() => {
  clearPlatformToken(); setApiActor(null); vi.unstubAllGlobals(); vi.restoreAllMocks()
})

describe('platform Bearer API boundary', () => {
  it('sends the login token in every protected API header and never in URLs or request bodies', async () => {
    const send = transport(), token = 'T'.repeat(43)
    setPlatformToken(token); setApiActor('owner')
    await api.getGatewayEngineStatus()
    await api.initializeGatewayRun('r')
    await api.listUsers()
    await api.listProjects()
    await api.getDynamicsCapabilityMatrix()
    await api.getTestTaskPreflight('t')
    for (const [path, init] of send.mock.calls) {
      expect(new Headers(init.headers).get('Authorization')).toBe('Bearer ' + token)
      expect(new Headers(init.headers).get('X-AW-User')).toBe('owner')
      expect(init).toMatchObject({ redirect: 'error', mode: 'same-origin' })
      expect(path + String(init.body)).not.toContain(token)
    }
  })

  it('keeps a new login token when a delayed response for an older token returns 401', async () => {
    const send = transport()
    setPlatformToken('A'.repeat(43))
    let deny!: (response: Response) => void
    send.mockReturnValueOnce(new Promise(resolve => { deny = resolve }))
    const first = api.getGatewayRun('old')
    setPlatformToken('B'.repeat(43))
    deny(new Response('{}', { status: 401 }))
    await expect(first).rejects.toMatchObject({ status: 401 })
    expect(getPlatformToken()).toBe('B'.repeat(43))
    send.mockResolvedValueOnce(new Response('{}', { status: 401 }))
    await expect(api.getGatewayRun('new')).rejects.toMatchObject({ status: 401 })
    expect(getPlatformToken()).toBeNull()
  })

  it('system identity is fixed to the verified login user, without separate run credential controls', async () => {
    vi.spyOn(api, 'listUsers').mockResolvedValue({ users: [fakeAppUser({ id: 'admin', role: 'admin' }), fakeAppUser()] })
    vi.spyOn(api, 'listAuditLogs').mockResolvedValue({ auditLogs: [], total: 0 })
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/system', component: SystemView }] })
    await router.push('/system')
    const pinia = createPinia(); setActivePinia(pinia); useSystemStore().bindSessionActor('admin')
    const wrapper = mount(SystemView, { global: { plugins: [pinia, router, ElementPlus] } })
    try {
      await flushPromises()
      const panel = wrapper.get('[data-testid="system-actor"]')
      expect(panel.text()).toContain('管理员')
      expect(panel.text()).toContain('更换身份时')
      expect(panel.find('select').exists()).toBe(false)
      expect(panel.find('input[type="password"]').exists()).toBe(false)
      expect(wrapper.findAll('button').some(button => button.text().includes('设为当前身份'))).toBe(false)
    } finally { wrapper.unmount() }
  })
})
