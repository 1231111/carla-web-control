import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createRouter, createMemoryHistory } from 'vue-router'
import BrakeReport from './BrakeReport.vue'
import { chart, completeReport, curveCsv, type BrakeReportData } from '../models/brakeReport'

function measured(): BrakeReportData {
  return {
    runId: 'run-B', productionAccepted: false, accuracy: 'missing-independent-reference',
    controller: 'carla-emergency-stop/v1', status: 'completed', reason: null, engine: '0.9.16',
    conditions: 'a'.repeat(64), frames: 4, triggerFrame: 91, stopFrame: 92, readback: { massKg: 1820 },
    brakeDistanceM: .75, brakeTimeS: .05, triggerSpeedKmh: 60, peakDecelMps2: 8,
    comparison: {
      baselineRunId: 'run-A', comparable: true,
      baseline: { brakeDistanceM: .71, brakeTimeS: .05, triggerSpeedKmh: 60.2, peakDecelMps2: 8.2, readback: { massKg: 1800 } },
      delta: { brakeDistanceM: .04, brakeTimeS: 0, triggerSpeedKmh: -.2, peakDecelMps2: -.2 },
    },
    curve: [
      { frame: 90, t: 0, phase: 'stabilize', speedKmh: 60, accel: 0, brake: .01, distance: 50 },
      { frame: 91, t: .05, phase: 'brake', speedKmh: 60, accel: -8, brake: 1, distance: 50.8 },
      { frame: 92, t: .1, phase: 'brake', speedKmh: .01, accel: -4, brake: 1, distance: 51.55 },
      { frame: 93, t: .15, phase: 'stopped', speedKmh: 0, accel: 0, brake: 1, distance: 51.56 },
    ],
  }
}

async function mountReport(report: BrakeReportData) {
  const router = createRouter({ history: createMemoryHistory(), routes: ['/', '/reports'].map(path => ({ path, component: {} })) })
  await router.push('/')
  return mount(BrakeReport, { props: { report }, global: { plugins: [router] } })
}

describe('单车紧急制动报告', () => {
  it('使用原生触发帧到停车帧的里程差，制动回读按比例展示，保留导出原值', () => {
    const report = completeReport(measured())!
    expect(chart(report, 'distance').points.map(p => p.value)).toEqual([0, .75])
    expect(chart(report, 'brake').points.map(p => p.value)).toEqual([1, 100, 100, 100])
    expect(chart(report, 'accel').ticks.map(t => t.value)).toEqual([-8, 0])
    expect(curveCsv(report.curve)).toContain('90,0,60,0,0.01,50')
  })

  it('在单一 Run 下展示基准、原生帧、实车精度限制及可复用的链接', async () => {
    const wrapper = await mountReport(measured())
    expect(wrapper.text()).toContain('缺少独立实车对照数据')
    expect(wrapper.text()).toContain('+0.04')
    expect(wrapper.text()).toContain('-0.20')
    expect(wrapper.text()).toContain('+20.00')
    expect(wrapper.get('a[href="/reports?runId=run-A"]').text()).toBe('run-A')
    expect(wrapper.get('a[href="/reports?runId=run-B"]').text()).toBe('测评报告')
    expect(wrapper.get('a[href="/?panel=replay&runId=run-B"]').text()).toBe('查看回放')
    expect(wrapper.get('a[href="/?baselineRunId=run-B#brake-trial"]').text()).toBe('从本次复测')
    await wrapper.findAll('button').find(b => b.text() === '制动距离')!.trigger('click')
    expect(wrapper.get('output').text()).toContain('帧 91')
    await wrapper.get('input').setValue('2')
    expect(wrapper.get('output').text()).toContain('0.75 m')
    wrapper.unmount()
  })

  it('不对缺帧、非数值、工况中止或跨版本结果生成虚假对比', async () => {
    const report = measured()
    report.comparison = { baselineRunId: 'run-A', comparable: false, reason: '版本不同' }
    const wrapper = await mountReport(report)
    expect(wrapper.text()).toContain('无法对比 · 版本不同')
    expect(wrapper.text()).not.toContain('变化量')
    wrapper.unmount()
    const gap = measured()
    gap.curve[2].frame++
    expect(completeReport(gap)).toBeNull()
    const damaged = measured()
    damaged.curve[1].accel = Number.NaN
    const damagedView = await mountReport(damaged)
    expect(damagedView.find('svg').exists()).toBe(false)
    expect(damagedView.find('[data-testid="brake-retest"]').exists()).toBe(false)
    damagedView.unmount()
    const incomplete = await mountReport({ ...report, status: 'incomplete', reason: '未确认停车', curve: [] })
    expect(incomplete.text()).toContain('未确认停车')
    expect(incomplete.text()).not.toContain('导出曲线')
    incomplete.unmount()
  })

  it('导出当前工况 JSON 并释放临时对象地址', async () => {
    const wrapper = await mountReport(measured())
    const createObjectURL = vi.fn().mockReturnValue('blob:mock')
    const revokeObjectURL = vi.fn()
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    vi.stubGlobal('URL', { createObjectURL, revokeObjectURL })
    try {
      await wrapper.findAll('button').find(b => b.text() === '导出工况 JSON')!.trigger('click')
      expect(click).toHaveBeenCalledOnce()
      expect(createObjectURL.mock.calls[0][0].type).toBe('application/json')
      expect(revokeObjectURL).toHaveBeenCalledWith('blob:mock')
      expect(document.querySelector('a[download]')).toBeNull()
    } finally {
      vi.unstubAllGlobals()
      click.mockRestore()
      wrapper.unmount()
    }
  })
})
