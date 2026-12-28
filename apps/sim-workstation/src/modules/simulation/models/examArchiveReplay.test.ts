import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, expect, it, vi } from 'vitest'
import type { ExamArchiveManifest, ExamArchivePage } from '../../algorithms/api/exam'
import { ExamReplaySession, replayContext, replayPage } from './examArchiveReplay'

function evidence(name = 'zero-replay-page-000') {
  return JSON.parse(readFileSync(resolve(process.cwd(), `../../docs/verification/business-closure-20261228/browser/${name}.json`), 'utf8')) as { manifest: ExamArchiveManifest; page: ExamArchivePage }
}
const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value))
function replayFixture() {
  const source = evidence(), initial = source.page.timeline[0]!
  // Explicit software pagination fixture for cancellation/timer tests, not native evidence.
  function shifted(value: unknown, frameId: number, simTimeSec: number): unknown {
    if (Array.isArray(value)) return value.map(item => shifted(item, frameId, simTimeSec))
    if (value !== null && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([key, item]) =>
      [key, key === 'frameId' ? frameId : key === 'simTimeSec' ? simTimeSec : shifted(item, frameId, simTimeSec)]))
    return value
  }
  const page = (offset: number): ExamArchivePage => ({ ...clone(source.page), offset, nextOffset: Math.min(offset + 8, source.manifest.frameCount),
    done: offset + 8 >= source.manifest.frameCount,
    timeline: Array.from({ length: Math.min(8, source.manifest.frameCount - offset) }, (_, index) => shifted(initial,
      Number(initial.frameId) + offset + index, Number(initial.simTimeSec) + (offset + index) * .05) as Record<string, unknown>) })
  return { ...source, pageAt: page }
}
afterEach(() => vi.useRealTimers())

it('extracts the actual UI input-frame OBB and distinct ego origin without using authoring F+1', () => {
  const { manifest, page } = evidence(), context = replayContext(manifest.runId, manifest), frames = replayPage(context, page)
  const first = frames[0]!, ego = first.actors.find(actor => actor.id === 'ego')!, lead = first.actors.find(actor => actor.id === 'lead')!
  expect(first.frameId).toBe(1601151919)
  expect(first.simTimeSec).toBe(215156.60056934506)
  expect(ego.center.y).toBe(-0.06849819586216216)
  expect(ego.origin!.y).toBe(2.0449081148399273e-06)
  expect(ego.halfExtents.x).toBe(2.3469998836517334)
  expect(lead.nativeId).toBe(179)
  expect(lead.center.x).toBe(8.522414176476538)
  expect(lead.polygon.length).toBeGreaterThanOrEqual(4)
  expect(first.checkpoints[0]).toMatchObject({ collisionVerdict: 'no-collision-observed', observedEventCount: 0, transition: false })
  expect(first.overlaps[0]).toEqual({ sourceId: 'geometry:ego:lead', overlap: false, signedGapM: 10.081773928625537 })
  expect(first.sha256).toBe((manifest.archive.frames as Array<{ sha256: string }>)[0]!.sha256)
})

it.each(['late', 'drop'])('retains actual %s event timing and does not promote undelivered diagnostics', kind => {
  const source = evidence(`${kind}-replay-page-096`), context = replayContext(source.manifest.runId, source.manifest)
  const frames = [...replayPage(context, source.page), ...replayPage(context, evidence(`${kind}-replay-page-104`).page)]
  const events = frames.flatMap(frame => frame.events)
  if (kind === 'late') {
    const delivered = events.find(value => value.positive && value.kind !== 'checkpoint-transition')!
    expect(delivered).toBeDefined()
    expect(delivered.receivedAtFrameId).toBe(delivered.eventFrameId + 1)
    expect(delivered.receivedAtSimTimeSec! - delivered.eventSimTimeSec!).toBeCloseTo(.05, 5)
    expect(delivered.detail).toContain('真实迟到交付')
    expect(delivered.detail).toContain('→ 0')
    expect(frames.some(frame => frame.checkpoints.some(value => value.transition))).toBe(true)
    expect(frames.every(frame => frame.actors.length === 2)).toBe(true)
  } else {
    expect(events.some(value => value.kind === 'dropped')).toBe(true)
    expect(events.every(value => !value.positive && value.receivedAtFrameId === null)).toBe(true)
    expect(frames.every(frame => frame.checkpoints.every(value => value.observedEventCount === 0))).toBe(true)
    expect(frames.some(frame => frame.checkpoints.some(value => value.evidenceStatus === 'insufficient'))).toBe(true)
  }
})

it.each(['seal', 'run', 'offset', 'missing', 'reorder', 'world', 'receipt', 'box', 'source-missing', 'source-duplicate', 'source-clock', 'source-unobserved', 'obb-dimensions'])('blocks %s corruption rather than skipping archived frames', mutation => {
  const { manifest, page } = evidence(), context = replayContext(manifest.runId, manifest)
  if (mutation === 'seal') page.sealSha256 = 'f'.repeat(64)
  if (mutation === 'run') page.runId = 'other'
  if (mutation === 'offset') page.offset = 1
  if (mutation === 'missing') page.timeline.splice(2, 1)
  if (mutation === 'reorder') [page.timeline[1], page.timeline[2]] = [page.timeline[2]!, page.timeline[1]!]
  const frame = page.timeline[0] as any
  if (mutation === 'world') frame.worldId = 'other'
  if (mutation === 'receipt') frame.vehicles[0].groundTruth.coverage.geometry.frameReceipt.expectedSources = []
  if (mutation === 'box') frame.vehicles[0].groundTruth.coverage.geometry.overlaps[0].participantBox.frameId++
  const geometry = frame.vehicles[0].groundTruth.coverage.geometry
  if (mutation === 'source-missing') geometry.sources.pop()
  if (mutation === 'source-duplicate') geometry.sources[1] = structuredClone(geometry.sources[0])
  if (mutation === 'source-clock') geometry.sources[0].frameId++
  if (mutation === 'source-unobserved') geometry.sources[0].status = 'unavailable'
  if (mutation === 'obb-dimensions') geometry.overlaps[0].egoBox.halfExtents.x += .1
  expect(() => replayPage(context, page, 0)).toThrow('阻断')
})

it('checks frozen run, frame SHA references and completed frame count before drawing', () => {
  for (const mutation of ['frozen-run', 'ref-sha', 'gap', 'total', 'budget']) {
    const { manifest } = evidence(), archive = manifest.archive as any
    if (mutation === 'frozen-run') archive.frozen.runId = 'other'
    if (mutation === 'ref-sha') archive.frames[0].sha256 = 'missing'
    if (mutation === 'gap') archive.frames[1].frameId++
    if (mutation === 'total') { archive.frames.pop(); manifest.frameCount-- }
    if (mutation === 'budget') archive.frozen.frameCount = 12001
    expect(() => replayContext(manifest.runId, manifest)).toThrow('阻断')
  }
})

it('ignores an obsolete async seek even if the transport resolves after AbortSignal', async () => {
  const fixture = replayFixture(), pending = new Map<number, (value: ExamArchivePage) => void>(), signals: AbortSignal[] = []
  const loader = vi.fn((_run: string, _seal: string, offset: number, signal: AbortSignal) => { signals.push(signal); return new Promise<ExamArchivePage>(resolve => pending.set(offset, resolve)) })
  const session = new ExamReplaySession(loader, () => undefined); session.attach(fixture.manifest.runId, fixture.manifest, fixture.page)
  const first = session.seek(16), second = session.seek(24)
  expect(signals[0]!.aborted).toBe(true)
  expect(session.state.frame).toBeNull()
  pending.get(24)!(fixture.pageAt(24)); await second
  pending.get(16)!(fixture.pageAt(16)); await first
  expect(session.state.index).toBe(24)
  expect(session.state.frame!.frameId).toBe(fixture.pageAt(24).timeline[0]!.frameId)
  expect(session.state.frames.some(value => value.index === 16)).toBe(false)
  session.dispose()
})

it('plays every actual next frame across bounded pages with its recorded simulation interval', async () => {
  vi.useFakeTimers()
  const fixture = replayFixture(), loader = vi.fn(async (_run: string, _seal: string, offset: number) => fixture.pageAt(offset)), seen: number[] = []
  const session = new ExamReplaySession(loader, state => { if (state.frame && seen[seen.length - 1] !== state.index) seen.push(state.index) })
  session.attach(fixture.manifest.runId, fixture.manifest, fixture.page); await session.seek(7); session.play()
  await vi.advanceTimersByTimeAsync(40)
  expect(session.state.index).toBe(7)
  await vi.advanceTimersByTimeAsync(11)
  expect(session.state.index).toBe(8)
  await vi.advanceTimersByTimeAsync(50)
  expect(session.state.index).toBe(9)
  expect(loader).toHaveBeenCalledWith(fixture.manifest.runId, fixture.manifest.sealSha256, 8, expect.any(AbortSignal))
  expect(seen.slice(-3)).toEqual([7, 8, 9])
  session.pause(); const index = session.state.index
  await vi.advanceTimersByTimeAsync(500)
  expect(session.state.index).toBe(index)
  session.dispose(); expect(vi.getTimerCount()).toBe(0)
})

it('stops and clears the picture on missing cross-page evidence without jumping to a later valid page', async () => {
  vi.useFakeTimers()
  const fixture = replayFixture(), bad = fixture.pageAt(8); bad.timeline[0]!.frameId = 9
  const loader = vi.fn(async () => bad), session = new ExamReplaySession(loader, () => undefined)
  session.attach(fixture.manifest.runId, fixture.manifest, fixture.page); await session.seek(7); session.play()
  await vi.advanceTimersByTimeAsync(200)
  expect(session.state.error).toContain('frameRef')
  expect(session.state.playing).toBe(false); expect(session.state.frame).toBeNull()
  expect(loader).toHaveBeenCalledTimes(1); expect(vi.getTimerCount()).toBe(0)
  session.dispose()
})

it('aborts pending page reads and clears state on run change or disposal', async () => {
  const fixture = replayFixture(), loader = vi.fn((_run: string, _seal: string, _offset: number, _signal: AbortSignal) => new Promise<ExamArchivePage>(() => undefined))
  const session = new ExamReplaySession(loader, () => undefined)
  session.attach(fixture.manifest.runId, fixture.manifest, fixture.page); void session.seek(16)
  const firstSignal = loader.mock.calls[0]![3]
  session.attach('other-run', fixture.manifest, fixture.page)
  expect(firstSignal.aborted).toBe(true)
  expect(session.state.frame).toBeNull(); expect(session.state.frames).toEqual([])
  session.attach(fixture.manifest.runId, fixture.manifest, fixture.page); void session.seek(24)
  const lastSignal = loader.mock.calls[1]![3]
  session.dispose(); expect(lastSignal.aborted).toBe(true)
  expect(session.state.frame).toBeNull(); expect(session.state.frames).toEqual([])
})

it('locates a real late delivery/transition by scanning bounded pages without promoting the pending frame', async () => {
  const source = evidence('late-replay-page-000')
  const loader = vi.fn(async (_run: string, _seal: string, offset: number) => evidence(`late-replay-page-${String(offset).padStart(3, '0')}`).page)
  const session = new ExamReplaySession(loader, () => undefined)
  session.attach(source.manifest.runId, source.manifest, source.page)
  await session.nextEvent()
  expect(session.state.error).toBe('')
  expect(session.state.frame!.events.some(value => value.kind === 'checkpoint-transition')).toBe(true)
  expect(session.state.frame!.events.some(value => value.positive && value.kind === 'late')).toBe(true)
  expect(loader.mock.calls.map(call => call[2])).toEqual([8, 16, 24, 32, 40, 48, 56, 64, 72, 80, 88, 96, 104])
  expect(session.state.frames.length).toBeLessThanOrEqual(32)
  expect(session.state.bookmarks.some(value => value.index === session.state.index)).toBe(true)
  session.dispose()
})

it('rejects a distant seek page from a different recorded world or clock before drawing', async () => {
  const fixture = replayFixture(), page = fixture.pageAt(24)
  function advanceClock(value: unknown): void {
    if (Array.isArray(value)) { value.forEach(advanceClock); return }
    if (value !== null && typeof value === 'object') for (const [key, item] of Object.entries(value)) {
      if (key === 'simTimeSec') (value as Record<string, unknown>)[key] = Number(item) + 1
      else advanceClock(item)
    }
  }
  page.timeline.forEach(advanceClock)
  const session = new ExamReplaySession(async () => page, () => undefined)
  session.attach(fixture.manifest.runId, fixture.manifest, fixture.page)
  await session.seek(24)
  expect(session.state.error).toContain('跨页原生世界或时钟')
  expect(session.state.frame).toBeNull()
  session.dispose()
})
