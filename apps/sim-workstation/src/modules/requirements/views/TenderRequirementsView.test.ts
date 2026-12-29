import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { api } from '../api/index'
import ElementPlus from 'element-plus'
import TenderRequirementsView from './TenderRequirementsView.vue'
import { TENDER_SOURCE } from '../models/catalog'

const wrappers: VueWrapper[] = []
function mountPage(): VueWrapper {
  const wrapper = mount(TenderRequirementsView, {
    global: {
      plugins: [ElementPlus],
      stubs: { RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' } },
    },
  })
  wrappers.push(wrapper)
  return wrapper
}
afterEach(() => { wrappers.splice(0).forEach((wrapper) => wrapper.unmount()); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('technical requirement traceability page', () => {
  it('shows provenance and clear review scope without creating a request or claiming acceptance', () => {
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    const wrapper = mountPage()
    expect(wrapper.get('[data-testid="tender-source-sha"]').text()).toBe(TENDER_SOURCE.sha256)
    expect(wrapper.get('[data-testid="requirements-boundary"]').text()).toContain('运行测评结果请在测评报告查看')
    expect(wrapper.get('[data-testid="requirements-counts"]').text()).toContain('86 条要求')
    expect(wrapper.findAll('tr[data-requirement]')).toHaveLength(100)
    expect(fetch).not.toHaveBeenCalled()
  })

  it('filters original source, expands the real quote and provides a separate feature route', async () => {
    const wrapper = mountPage()
    await wrapper.get('input[placeholder="搜索条款、原文、指标或来源编号"]').setValue('B1140')
    expect(wrapper.findAll('tr[data-requirement]')).toHaveLength(1)
    expect(wrapper.get('a[href="/cloud-control"]').text()).toBe('云控协同')
    const button = wrapper.get('button.detail-toggle')
    expect(button.attributes('aria-expanded')).toBe('false')
    await button.trigger('click')
    expect(wrapper.get('blockquote').text()).toContain('同时模拟至少4辆')
    expect(wrapper.get('[data-testid="requirement-evidence"]').text()).toContain('尚未接入')
    expect(wrapper.get('button.detail-toggle').attributes('aria-expanded')).toBe('true')
    await button.trigger('click')
    expect(wrapper.find('blockquote').exists()).toBe(false)
  })

  it('combines important-clause filtering with search, has an empty state and can reset', async () => {
    const wrapper = mountPage()
    await wrapper.get('[data-testid="requirements-critical"]').setValue(true)
    expect(wrapper.findAll('tr[data-requirement]')).toHaveLength(23)
    await wrapper.get('input[placeholder="搜索条款、原文、指标或来源编号"]').setValue('B1136')
    expect(wrapper.findAll('tr[data-requirement]')).toHaveLength(0)
    expect(wrapper.text()).toContain('没有符合筛选条件的技术条款')
    await wrapper.get('.filters button.aw-button').trigger('click')
    expect(wrapper.findAll('tr[data-requirement]')).toHaveLength(100)
    expect(wrapper.get('[data-testid="requirements-visible-count"]').text()).toBe('显示 100 / 100 条原文记录')
  })
})

describe('能力注册读取与历史入口迁移', () => {
  it('保留历史审查，并列显示当前隔离云控的能力和未验收限制', async () => {
    vi.spyOn(api, 'capabilityRegistry').mockResolvedValue({
      version: 'fleet', productionAccepted: false, sha256: 'a'.repeat(64), modes: [],
      capabilities: [{ id: 'B1140', clause: '2.4', status: 'partial', evidenceLevel: 'software',
        version: 'v1', productPath: '/cloud-control', engineApplication: '四车协同运行', readback: '逐车指令',
        limitations: ['仅限隔离环境'] }],
    })
    const wrapper = mountPage()
    await wrapper.get('input[placeholder="搜索条款、原文、指标或来源编号"]').setValue('B1140')
    await wrapper.get('button.detail-toggle').trigger('click')
    await wrapper.get('[data-testid="read-capabilities"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="requirement-evidence"]').text()).toContain('尚未接入')
    expect(wrapper.get('.requirement-detail').text()).toContain('当前服务 · fleet · 部分支持')
    expect(wrapper.get('.requirement-detail').text()).toContain('仅限隔离环境')
  })
  it('未读取能力时如实标注历史审查，展开条款可跳报告与证据档案', async () => {
    const wrapper = mountPage()
    expect(wrapper.get('[data-testid="registry-not-read"]').text()).toContain('不代表当前服务状态')
    await wrapper.get('input[placeholder="搜索条款、原文、指标或来源编号"]').setValue('B1140')
    await wrapper.get('button.detail-toggle').trigger('click')
    expect(wrapper.get('[data-testid="requirement-report-link"]').attributes('href')).toBe('/reports')
    expect(wrapper.get('[data-testid="requirement-evidence-link"]').attributes('href')).toBe('/data-center')
  })
  it('能力读取失败给重试下一步，筛选无结果可清除', async () => {
    vi.spyOn(api, 'capabilityRegistry').mockRejectedValue(new Error('后端未启动'))
    const wrapper = mountPage()
    await wrapper.get('[data-testid="read-capabilities"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="registry-failure"]').text()).toContain('重试')
    await wrapper.get('input[placeholder="搜索条款、原文、指标或来源编号"]').setValue('不存在的条款xyz')
    expect(wrapper.text()).toContain('没有符合筛选条件的技术条款')
    await wrapper.get('[data-testid="requirements-empty-reset"]').trigger('click')
    expect(wrapper.findAll('tr[data-requirement]')).toHaveLength(100)
  })
  it('历史证据不改写，功能链接直接进入新中心', () => {
    const wrapper = mountPage()
    const paths = wrapper.findAll('a').map(link => link.attributes('href'))
    expect(paths).toContain('/scene-assets?source=scenario')
    expect(paths).toContain('/scene-assets?source=resource&kind=vehicle')
    for (const removed of ['/scenarios', '/vehicles', '/sensors', '/environments', '/closed-loop', '/test-plans']) {
      expect(paths).not.toContain(removed)
    }
    expect(wrapper.get('[data-testid="tender-source-sha"]').text()).toBe(TENDER_SOURCE.sha256)
  })
})
