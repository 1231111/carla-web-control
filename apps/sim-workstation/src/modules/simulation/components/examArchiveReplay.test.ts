import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ExamArchiveReplay from './ExamArchiveReplay.vue'
import { examApi, type ExamArchiveManifest, type ExamArchivePage } from '../../algorithms/api/exam'

vi.mock('../../algorithms/api/exam', () => ({ examApi: { archivePage: vi.fn() } }))
function evidence(name = 'zero-replay-page-000') {
  return JSON.parse(readFileSync(resolve(process.cwd(), `../../docs/verification/business-closure-20261228/browser/${name}.json`), 'utf8')) as { manifest: ExamArchiveManifest; page: ExamArchivePage }
}
afterEach(() => { vi.useRealTimers(); vi.clearAllMocks() })

it('renders actual archived frame identities, OBBs and provisional verdict with explicit scope', () => {
  const source = evidence(), wrapper = mount(ExamArchiveReplay, { props: { runId: source.manifest.runId, manifest: source.manifest, initialPage: source.page } })
  expect(wrapper.get('[aria-label="封存二维轨迹回放"]').text()).toContain(source.manifest.runId)
  expect(wrapper.get('.frame-label').text()).toContain('1601151919')
  expect(wrapper.get('svg').findAll('polygon')).toHaveLength(2)
  expect(wrapper.text()).toContain('非录像 / 非三维地图 · 不插值')
  expect(wrapper.text()).toContain('仅冻结参与者OBB覆盖')
  expect(wrapper.text()).toContain('no-collision-observed / provisional-complete')
  expect(wrapper.text()).toContain('final=false，非最终通过结论')
  expect(wrapper.findAll('button').map(value => value.text())).toEqual(['播放', '‹', '›', '定位下一事件'])
  expect(examApi.archivePage).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('plays two distinct native frames and pause stops further scheduled changes', async () => {
  vi.useFakeTimers()
  const source = evidence(), wrapper = mount(ExamArchiveReplay, { props: { runId: source.manifest.runId, manifest: source.manifest, initialPage: source.page } })
  const original = wrapper.get('.frame-label').text()
  await wrapper.get('[aria-label="播放归档回放"]').trigger('click')
  await vi.advanceTimersByTimeAsync(55)
  expect(wrapper.get('.frame-label').text()).not.toBe(original)
  expect(wrapper.get('.frame-label').text()).toContain('1601151920')
  await wrapper.get('[aria-label="暂停归档回放"]').trigger('click')
  const paused = wrapper.get('.frame-label').text()
  await vi.advanceTimersByTimeAsync(100)
  expect(wrapper.get('.frame-label').text()).toBe(paused)
  wrapper.unmount(); expect(vi.getTimerCount()).toBe(0)
})

it('seeks an actual page through the same Run/seal endpoint and blocks cross-seal substitution', async () => {
  const source = evidence(), next = evidence('zero-replay-page-008')
  vi.mocked(examApi.archivePage).mockResolvedValue(next.page)
  const wrapper = mount(ExamArchiveReplay, { props: { runId: source.manifest.runId, manifest: source.manifest, initialPage: source.page } })
  await wrapper.get('[aria-label="封存帧进度"]').setValue('8'); await flushPromises()
  expect(examApi.archivePage).toHaveBeenCalledWith(source.manifest.runId, source.manifest.sealSha256, 8, expect.any(AbortSignal))
  expect(wrapper.get('.frame-label').text()).toContain(String(next.page.timeline[0]!.frameId))
  const wrong = evidence('zero-replay-page-008').page; wrong.offset = 16; wrong.nextOffset = 24; wrong.sealSha256 = 'f'.repeat(64)
  vi.mocked(examApi.archivePage).mockResolvedValue(wrong)
  await wrapper.get('[aria-label="封存帧进度"]').setValue('16'); await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('封存回放阻断')
  expect(wrapper.find('svg').exists()).toBe(false)
  wrapper.unmount()
})

it('shows actual late occurrence/delivery and drop diagnostic without invented static actors', () => {
  for (const kind of ['late', 'drop']) {
    const source = evidence(`${kind}-replay-page-104`)
    const wrapper = mount(ExamArchiveReplay, { props: { runId: source.manifest.runId, manifest: source.manifest, initialPage: source.page } })
    expect(wrapper.findAll('polygon')).toHaveLength(2)
    if (kind === 'late') {
      expect(wrapper.text()).toContain('真实迟到交付')
      expect(wrapper.text()).toContain('本帧判定转换')
      expect(wrapper.text()).toContain('→ 0')
    } else expect(wrapper.text()).not.toContain('原生OBB重叠')
    wrapper.unmount()
  }
})

it('clears cross-Run images immediately and aborts a pending request on unmount', async () => {
  const source = evidence()
  vi.mocked(examApi.archivePage).mockImplementation(() => new Promise(() => undefined))
  const wrapper = mount(ExamArchiveReplay, { props: { runId: source.manifest.runId, manifest: source.manifest, initialPage: source.page } })
  await wrapper.get('[aria-label="封存帧进度"]').setValue('24')
  const signal = vi.mocked(examApi.archivePage).mock.calls[0]![3]!
  expect(signal.aborted).toBe(false)
  wrapper.unmount(); expect(signal.aborted).toBe(true)
  const second = mount(ExamArchiveReplay, { props: { runId: source.manifest.runId, manifest: source.manifest, initialPage: source.page } })
  await second.setProps({ runId: 'other-run' })
  expect(second.find('svg').exists()).toBe(false)
  expect(second.get('[role="alert"]').text()).toContain('清单身份')
  second.unmount()
})
