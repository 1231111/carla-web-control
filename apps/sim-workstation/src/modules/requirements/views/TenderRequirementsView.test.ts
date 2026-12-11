import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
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
afterEach(() => { wrappers.splice(0).forEach((wrapper) => wrapper.unmount()); vi.unstubAllGlobals() })

describe('technical requirement traceability page', () => {
  it('shows provenance and clear review scope without creating a request or claiming acceptance', () => {
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    const wrapper = mountPage()
    expect(wrapper.get('[data-testid="tender-source-sha"]').text()).toBe(TENDER_SOURCE.sha256)
    expect(wrapper.get('[data-testid="requirements-boundary"]').text()).toContain('运行测评结果请在测试报告查看')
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
