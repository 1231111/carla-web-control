import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { page, type ExamPage } from './exam-center.fixture'
import ExamArchiveReplay from '../../simulation/components/ExamArchiveReplay.vue'
import { examApi, type ExamArchiveManifest, type ExamArchivePage } from '../api/exam'
vi.mock('../api/exam', () => ({ examApi: { compare: vi.fn(), scenarioPreflight: vi.fn(), shadow: vi.fn(), shadowAction: vi.fn(), nativeSource: vi.fn(), nativeAssets: vi.fn(), officialScenes: vi.fn(), officialScene: vi.fn(), publishOfficial: vi.fn(), catalog: vi.fn(), metrics: vi.fn(), algorithms: vi.fn(), tasks: vi.fn(), scenarios: vi.fn(), versions: vi.fn(), register: vi.fn(), check: vi.fn(), freeze: vi.fn(), start: vi.fn(), run: vi.fn(), stop: vi.fn(), evidence: vi.fn(), archiveManifest: vi.fn(), archivePage: vi.fn() } }))
afterEach(() => { vi.restoreAllMocks(); vi.clearAllMocks() })
// Minimal software evidence fixture for actual parent/child mounting; this is not a formal Run.
function replayFixture(runId = 'replay-run', seal = 'a'.repeat(64)) {
  const count = 10, safety = { contractVersion: 'aw-hil.safety-plan/2', roster: [{ actorId: 'ego' }], expectedSources: [], geometry: { expectedPairs: [] } }
  const frames = Array.from({ length: count }, (_, index) => {
    const frameId = 100 + index, simTimeSec = 1 + index * .05
    const identity = { runId, vehicleId: 'ego', frameId, simTimeSec }
    const egoBox = { schemaVersion: 'aw-hil.native-obb/1', actorId: 'ego', nativeActorId: 1, worldId: '123', frameId, simTimeSec, source: 'carla-native-snapshot.find', center: { x: index, y: 2, z: .7 }, halfExtents: { x: 2, y: 1, z: .7 }, axes: [{ x: 1, y: 0, z: 0 }, { x: 0, y: 1, z: 0 }, { x: 0, y: 0, z: 1 }] }
    return { contractVersion: 'aw-hil.exam-evidence-frame/1', runId, frameId, simTimeSec, worldId: '123', vehicles: [{ vehicleId: 'ego', groundTruth: { ...identity, ego: { position: { x: index, y: 2, z: .7 }, orientation: { yaw: 0 } }, collisions: [], coverage: {
      geometry: { ...identity, contractVersion: 'aw-hil.safety-observation/2', worldId: '123', complete: true, source: 'carla-native-snapshot.find', expectedPairs: [], frameReceipt: { ...identity, contractVersion: 'aw-hil.safety-frame-receipt/2', expectedSources: [], complete: true, receivedCount: 0, missingSources: [] }, missingSources: [], egoBox, overlaps: [], sources: [] },
      collision: { receipt: { ...identity, anomalies: [] } },
    } } }] }
  })
  const manifest: ExamArchiveManifest = { contractVersion: 'aw-hil.exam-archive-manifest/1', runId, sealSha256: seal, frameCount: count, productionAccepted: false, archive: {
    contractVersion: 'aw-hil.exam-archive/1', runId, productionAccepted: false, frozenSha256: 'b'.repeat(64), frames: frames.map(frame => ({ frameId: frame.frameId, sha256: 'c'.repeat(64) })),
    frozen: { contractVersion: 'aw-hil.exam-run/2', runId, frameCount: count, safetyObservation: safety, scenario: { actors: [{ id: 'ego', role: 'ego' }] } },
    result: { runId, status: 'completed', determinismEvidence: { clock: { fixedDeltaSeconds: .05 } } },
  } }
  const archivePage = (offset: number): ExamArchivePage => ({ contractVersion: 'aw-hil.exam-archive-page/1', runId, sealSha256: seal, frameCount: count, offset, nextOffset: Math.min(offset + 8, count), done: offset + 8 >= count, timeline: frames.slice(offset, offset + 8), productionAccepted: false })
  return { manifest, archivePage }
}
async function readReplay(w: ExamPage, runId = 'replay-run') {
  await w.get('[aria-label="Run ID"]').setValue(runId)
  await w.findAll('button').find(button => button.text() === '回放')!.trigger('click'); await flushPromises()
}

it('只为当前同Run封存回放挂载组件，精确传入manifest和首屏页；评价/归档/换Run卸载', async () => {
  const w = await page(), fixture = replayFixture()
  vi.mocked(examApi.archiveManifest).mockResolvedValue(fixture.manifest)
  vi.mocked(examApi.archivePage).mockImplementation(async (_run, _seal, offset) => fixture.archivePage(offset))
  await w.get('[aria-label="Run ID"]').setValue('replay-run')
  await w.findAll('button').find(button => button.text() === '归档')!.trigger('click'); await flushPromises()
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(false)
  await readReplay(w)
  const replay = w.getComponent(ExamArchiveReplay)
  expect(replay.props()).toEqual({ runId: 'replay-run', manifest: fixture.manifest, initialPage: fixture.archivePage(0) })
  expect(w.get('[aria-label="证据原件与分页"]').text()).toContain('独立于播放器进度')
  await w.findAll('button').find(button => button.text() === '下一页证据')!.trigger('click'); await flushPromises()
  expect(w.getComponent(ExamArchiveReplay).vm).toBe(replay.vm)
  expect(w.getComponent(ExamArchiveReplay).props('initialPage').offset).toBe(0)
  expect(w.get('[aria-label="归档分页"]').text()).toContain('9–10 / 10')
  vi.mocked(examApi.evidence).mockResolvedValue({ runId: 'replay-run', verdict: 'passed' })
  await w.findAll('button').find(button => button.text() === '评价')!.trigger('click'); await flushPromises()
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(false)
  await readReplay(w)
  await w.findAll('button').find(button => button.text() === '归档')!.trigger('click'); await flushPromises()
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(false)
  await readReplay(w)
  await w.get('[aria-label="Run ID"]').setValue('different-run')
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(false)
  w.unmount()
})

it.each(['manifest-run', 'page-run', 'seal', 'contract'] as const)('回放%s不匹配时不挂载，不沿用旧播放器', async mismatch => {
  const w = await page(), fixture = replayFixture()
  vi.mocked(examApi.archiveManifest).mockResolvedValue(fixture.manifest)
  vi.mocked(examApi.archivePage).mockResolvedValue(fixture.archivePage(0))
  await readReplay(w)
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(true)
  const manifest = { ...fixture.manifest }, archiveDataPage = { ...fixture.archivePage(0) }
  if (mismatch === 'manifest-run') manifest.runId = 'wrong-run'
  if (mismatch === 'page-run') archiveDataPage.runId = 'wrong-run'
  if (mismatch === 'seal') archiveDataPage.sealSha256 = 'd'.repeat(64)
  if (mismatch === 'contract') Object.assign(archiveDataPage, { contractVersion: 'invalid-contract' })
  vi.mocked(examApi.archiveManifest).mockResolvedValue(manifest)
  vi.mocked(examApi.archivePage).mockResolvedValue(archiveDataPage)
  await w.findAll('button').find(button => button.text() === '回放')!.trigger('click'); await flushPromises()
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(false)
  w.unmount()
})

it('同Run读取不同seal强制新播放器，上一Run迟到分页不挂载', async () => {
  const w = await page(), first = replayFixture(), second = replayFixture('replay-run', 'd'.repeat(64))
  vi.mocked(examApi.archiveManifest).mockResolvedValue(first.manifest)
  vi.mocked(examApi.archivePage).mockResolvedValue(first.archivePage(0))
  await readReplay(w)
  const firstPlayer = w.getComponent(ExamArchiveReplay).vm
  vi.mocked(examApi.archiveManifest).mockResolvedValue(second.manifest)
  vi.mocked(examApi.archivePage).mockResolvedValue(second.archivePage(0))
  await readReplay(w)
  expect(w.getComponent(ExamArchiveReplay).vm === firstPlayer).toBe(false)
  expect(w.getComponent(ExamArchiveReplay).props('manifest').sealSha256).toBe('d'.repeat(64))
  let finish!: (page: ExamArchivePage) => void
  vi.mocked(examApi.archivePage).mockReturnValue(new Promise(resolve => { finish = resolve }))
  await w.findAll('button').find(button => button.text() === '回放')!.trigger('click'); await flushPromises()
  await w.get('[aria-label="Run ID"]').setValue('new-run')
  finish(second.archivePage(0)); await flushPromises()
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(false)
  expect(w.find('[aria-label="归档分页"]').exists()).toBe(false)
  w.unmount()
})

it('真实回放子组件显示原帧OBB且逐帧可用，播放器游标与原件分页互不重置', async () => {
  const w = await page({ realReplay: true }), fixture = replayFixture()
  vi.mocked(examApi.archiveManifest).mockResolvedValue(fixture.manifest)
  vi.mocked(examApi.archivePage).mockImplementation(async (_run, _seal, offset) => fixture.archivePage(offset))
  await readReplay(w)
  const player = w.get('[aria-label="封存二维轨迹回放"]')
  expect(player.find('[role="alert"]').exists()).toBe(false)
  expect(player.get('[aria-label="原生OBB二维投影与已读取轨迹"]').findAll('polygon')).toHaveLength(1)
  expect(player.text()).toContain('原始帧 100 · 仿真 1.000000 s')
  await player.get('[aria-label="下一原始帧"]').trigger('click'); await flushPromises()
  expect(player.text()).toContain('原始帧 101 · 仿真 1.050000 s')
  await w.findAll('button').find(button => button.text() === '下一页证据')!.trigger('click'); await flushPromises()
  expect(w.get('[aria-label="归档分页"]').text()).toContain('9–10 / 10')
  expect(player.text()).toContain('原始帧 101 · 仿真 1.050000 s')
  await w.findAll('button').find(button => button.text() === '上一页证据')!.trigger('click'); await flushPromises()
  await player.get('[aria-label="封存帧进度"]').setValue('9'); await flushPromises()
  expect(player.text()).toContain('原始帧 109 · 仿真 1.450000 s')
  expect(w.get('[aria-label="归档分页"]').text()).toContain('1–8 / 10')
  expect(w.getComponent(ExamArchiveReplay).props('initialPage').offset).toBe(0)
  w.unmount()
})

it('真实回放子组件换Run立即卸载并取消其在途分页，晚到原帧不恢复旧画面', async () => {
  const w = await page({ realReplay: true }), fixture = replayFixture()
  vi.mocked(examApi.archiveManifest).mockResolvedValue(fixture.manifest)
  let pendingSignal: AbortSignal | undefined, finish!: (value: ExamArchivePage) => void
  vi.mocked(examApi.archivePage).mockImplementation((_run, _seal, offset, signal) => {
    if (offset === 0) return Promise.resolve(fixture.archivePage(0))
    pendingSignal = signal
    return new Promise(resolve => { finish = resolve })
  })
  await readReplay(w)
  await w.get('[aria-label="封存帧进度"]').setValue('9'); await flushPromises()
  expect(pendingSignal?.aborted).toBe(false)
  await w.get('[aria-label="Run ID"]').setValue('different-run'); await flushPromises()
  expect(pendingSignal?.aborted).toBe(true)
  expect(w.find('[aria-label="封存二维轨迹回放"]').exists()).toBe(false)
  finish(fixture.archivePage(8)); await flushPromises()
  expect(w.find('[aria-label="封存二维轨迹回放"]').exists()).toBe(false)
  expect(w.text()).not.toContain('原始帧 109')
  w.unmount()
})

