import { randomBytes } from 'node:crypto'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { api, setApiActor } from './api'
import { fakeAppUser } from './test-helpers'
import SystemView from './modules/system/views/SystemView.vue'

// Synthetic per-test credentials. Never send them to a real service.
const fresh = () => randomBytes(32).toString('base64url')
function transport() {
  const send = vi.fn(async (_path: string, _init: RequestInit) =>
    new Response(JSON.stringify({ code: 0, data: {} })))
  vi.stubGlobal('fetch', send)
  return send
}
afterEach(() => {
  setApiActor(null)
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('运行访问凭据', () => {
  it('未选身份、格式不符时不接受凭据，无默认管理员或持久化', async () => {
    const send = transport()
    const token = fresh()
    expect(() => api.setRunCredential(token)).toThrow('身份')
    await api.getGatewayEngineStatus()
    const initial = new Headers(send.mock.calls[0][1].headers)
    expect(initial.has('Authorization') || initial.has('X-AW-User')).toBe(false)
    setApiActor('operator')
    for (const invalid of ['', ' '.repeat(43), token.slice(1), token + '\n', token.repeat(3)]) {
      expect(() => api.setRunCredential(invalid)).toThrow('凭据')
    }
    api.setRunCredential(token)
    expect(JSON.stringify([localStorage, sessionStorage])).not.toContain(token)
    api.clearRunCredential()
    await api.getGatewayRun('after-clear')
    expect(new Headers(send.mock.calls[1][1].headers).has('Authorization')).toBe(false)
  })

  it('凭据只送受保护的同源管理请求，拒绝重定向', async () => {
    const send = transport()
    const token = fresh()
    setApiActor('owner')
    api.setRunCredential(token)
    await api.getGatewayEngineStatus()
    await api.initializeGatewayRun('r')
    await api.brakeTrialAction('r', 'emergency-stop')
    await api.reconcileGatewayRun('r')
    await api.brakeTrialAction('r', 'abort-stop-test')
    await api.releaseGatewayRun('r')
    await api.getDynamicsReport('r')
    await api.submitTestTask('t')
    for (const [path, init] of send.mock.calls) {
      expect(new Headers(init.headers).get('Authorization') === 'Bearer ' + token).toBe(true)
      expect(new Headers(init.headers).get('X-AW-User')).toBe('owner')
      expect(init).toMatchObject({ redirect: 'error', mode: 'same-origin' })
      expect(path + String(init.body)).not.toContain(token)
    }
    send.mockClear()
    await api.listUsers()
    await api.getDynamicsCapabilityMatrix()
    await api.getTestTaskPreflight('t')
    await api.getGatewayRun('..')
    for (const [, init] of send.mock.calls) expect(new Headers(init.headers).has('Authorization')).toBe(false)
    const base = document.createElement('base')
    base.href = 'https://other.invalid/'
    document.head.appendChild(base)
    try {
      await expect(api.getGatewayRun('r')).rejects.toThrow('同源')
      expect(send).toHaveBeenCalledTimes(4)
    } finally { base.remove() }
  })

  it('身份切换、清除和 401 撤销原凭据，迟到的旧响应不能撤销新凭据，不重试', async () => {
    const send = transport()
    setApiActor('first')
    api.setRunCredential(fresh())
    let deny!: (response: Response) => void
    send.mockReturnValueOnce(new Promise(resolve => { deny = resolve }))
    const first = api.getGatewayRun('old')
    setApiActor('next')
    expect(api.hasRunCredential).toBe(false)
    const token = fresh()
    api.setRunCredential(token)
    deny(new Response('{}', { status: 401 }))
    await expect(first).rejects.toMatchObject({ status: 401 })
    expect(api.hasRunCredential).toBe(true)
    send.mockResolvedValueOnce(new Response(JSON.stringify({ message: 'denied ' + token }), { status: 401 }))
    await expect(api.getGatewayRun('new')).rejects.not.toThrow(token)
    expect(send).toHaveBeenCalledTimes(2)
    expect(api.hasRunCredential).toBe(false)
  })

  it('从表中明确选择管理员，暂存后输入框清空，切换撤销，暂存不表示已通过认证', async () => {
    vi.spyOn(api, 'listUsers').mockResolvedValue({ users: [fakeAppUser({ id: 'admin', role: 'admin' }), fakeAppUser()] })
    vi.spyOn(api, 'listAuditLogs').mockResolvedValue({ auditLogs: [], total: 0 })
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/system', component: SystemView }] })
    await router.push('/system')
    const wrapper = mount(SystemView, { global: { plugins: [createPinia(), router, ElementPlus] } })
    try {
      await flushPromises()
      const panel = wrapper.get('[data-testid="system-actor"]')
      expect(panel.text()).toContain('未选择')
      const input = panel.get<HTMLInputElement>('input[type="password"]')
      expect(input.element.disabled).toBe(true)
      const choose = async (i: number) => wrapper.findAll('[data-testid="user-row"]')[i].get('button').trigger('click')
      await choose(0)
      await input.setValue(fresh())
      await panel.get('[data-testid="run-credential-apply"]').trigger('click')
      expect(api.hasRunCredential).toBe(true)
      expect(input.element.value).toBe('')
      expect(panel.text()).toContain('待服务端核验')
      await panel.get('[data-testid="run-credential-clear"]').trigger('click')
      expect(api.hasRunCredential).toBe(false)
      await input.setValue(fresh())
      await choose(1)
      expect(input.element.value).toBe('')
      expect(api.hasRunCredential).toBe(false)
    } finally { wrapper.unmount() }
  })
})
