import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { api } from '../api/index'
import BusinessLoopView from './BusinessLoopView.vue'

const wrappers: VueWrapper[] = []
afterEach(() => {
  wrappers.splice(0).forEach(w => w.unmount())
  vi.restoreAllMocks()
})

function mockApi(): void {
  vi.spyOn(api, 'listProjects').mockResolvedValue({
    projects: [{ id: 'p1', code: 'demo', name: '演示项目', status: 'active', createdAt: '', updatedAt: '' }],
  })
  vi.spyOn(api, 'listRequirements').mockResolvedValue({
    requirements: [{
      id: 'r1', projectId: 'p1', code: 'REQ-001', title: '制动距离达标',
      description: '', status: 'verified', version: 2, createdAt: '', updatedAt: '2026-12-21',
    }],
  })
  vi.spyOn(api, 'listDefects').mockResolvedValue({
    defects: [{
      id: 'd1', projectId: 'p1', title: '归档丢包', description: '', severity: 'major',
      status: 'open', requirementIds: ['r1'], taskId: null, runId: null, owner: '张三',
      remediation: null, retestTaskId: null, retestVerdict: null, reason: null,
      history: [], createdAt: '', updatedAt: '',
    }],
  })
  vi.spyOn(api, 'listAcceptances').mockResolvedValue({ acceptances: [] })
}

describe('闭环验收页', () => {
  it('需求/缺陷/验收三页签中文列表与计数', async () => {
    mockApi()
    const wrapper = mount(BusinessLoopView, { global: { plugins: [ElementPlus] } })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.findAll('[data-testid="bl-req-row"]')).toHaveLength(1)
    expect(wrapper.text()).toContain('制动距离达标')
    expect(wrapper.text()).toContain('已验证')
    await wrapper.get('[data-testid="bl-tab-defects"]').trigger('click')
    expect(wrapper.findAll('[data-testid="bl-defect-row"]')).toHaveLength(1)
    expect(wrapper.text()).toContain('未关闭 1')
    expect(wrapper.text()).toContain('开始整改')
    await wrapper.get('[data-testid="bl-tab-acceptances"]').trigger('click')
    expect(wrapper.text()).toContain('暂无验收记录')
  })

  it('追溯弹窗展示用例任务缺陷链', async () => {
    mockApi()
    vi.spyOn(api, 'requirementTraceability').mockResolvedValue({
      requirement: {
        id: 'r1', projectId: 'p1', code: 'REQ-001', title: '制动距离达标',
        description: '', status: 'verified', version: 2, createdAt: '', updatedAt: '',
      },
      cases: [{ testPlanId: 'plan1', planVersion: 1, caseId: 'c1', caseName: '紧急制动', expected: {}, checkpoints: [] }],
      tasks: [{ id: 't1', name: '制动任务', status: 'completed', runIds: ['run1'] }],
      defects: [{ id: 'd1', title: '归档丢包', severity: 'major', status: 'open' }],
    })
    const wrapper = mount(BusinessLoopView, { global: { plugins: [ElementPlus] } })
    wrappers.push(wrapper)
    await flushPromises()
    const traceBtn = wrapper.findAll('button').find(b => b.text() === '追溯')!
    await traceBtn.trigger('click')
    await flushPromises()
    expect(wrapper.text() + document.body.textContent).toContain('紧急制动')
    expect(wrapper.text() + document.body.textContent).toContain('制动任务')
  })
})
