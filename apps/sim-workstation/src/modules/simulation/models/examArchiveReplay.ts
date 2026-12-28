import type { ExamArchiveManifest, ExamArchivePage } from '../../algorithms/api/exam'

type Row = Record<string, unknown>
export interface ReplayPoint { x: number; y: number; z: number }
export interface ReplayActor {
  id: string; nativeId: number; center: ReplayPoint; halfExtents: ReplayPoint; axes: ReplayPoint[]
  polygon: Array<{ x: number; y: number }>; origin: ReplayPoint | null; yawRad: number | null
}
export interface ReplayEvent {
  id: string; kind: string; sourceId: string; eventFrameId: number; receivedAtFrameId: number | null
  eventSimTimeSec: number | null; receivedAtSimTimeSec: number | null; detail: string; positive: boolean
}
export interface ReplayFrame {
  index: number; frameId: number; simTimeSec: number; worldId: string; sha256: string
  actors: ReplayActor[]; overlaps: Array<{ sourceId: string; overlap: boolean; signedGapM: number }>
  events: ReplayEvent[]; checkpoints: Array<{ vehicleId: string; collisionVerdict: string; evidenceStatus: string;
    observedEventCount: number; geometryContactCount: number; reasons: string[]; transition: boolean }>
}
export interface ReplayContext {
  runId: string; seal: string; frozenSha256: string; refs: Array<{ frameId: number; sha256: string }>
  safety: Row; testedIds: string[]; step: number | null
}
export interface ReplayState {
  context: ReplayContext | null; frame: ReplayFrame | null; index: number; busy: boolean
  playing: boolean; error: string; frames: ReplayFrame[]; bookmarks: Array<{ index: number; label: string }>
}
const SHA = /^[0-9a-f]{64}$/
function need(ok: unknown, reason: string): asserts ok { if (!ok) throw new Error('封存回放阻断：' + reason) }
function row(value: unknown, reason: string): Row { need(value !== null && typeof value === 'object' && !Array.isArray(value), reason); return value as Row }
function list(value: unknown, reason: string): unknown[] { need(Array.isArray(value), reason); return value }
function integer(value: unknown): value is number { return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 }
function finite(value: unknown): value is number { return typeof value === 'number' && Number.isFinite(value) }
function text(value: unknown): value is string { return typeof value === 'string' && value.length > 0 }
function vector(value: unknown): ReplayPoint { const v = row(value, '缺少原生坐标'); need(['x', 'y', 'z'].every(key => finite(v[key])), '原生坐标不是有限值'); return { x: v.x as number, y: v.y as number, z: v.z as number } }
function stable(value: unknown): string {
  if (Array.isArray(value)) return '[' + value.map(stable).join(',') + ']'
  if (value !== null && typeof value === 'object') return '{' + Object.keys(value).sort().map(key => JSON.stringify(key) + ':' + stable((value as Row)[key])).join(',') + '}'
  return JSON.stringify(value) ?? 'undefined'
}
function same(a: unknown, b: unknown): boolean { return stable(a) === stable(b) }
function identity(value: Row, context: ReplayContext, frame: Row, vehicleId?: string) {
  need(value.runId === context.runId && value.frameId === frame.frameId && value.simTimeSec === frame.simTimeSec
    && (vehicleId === undefined || value.vehicleId === vehicleId), 'Run / 车辆 / 帧 / 仿真时刻不符')
}

export function replayContext(runId: string, manifest: ExamArchiveManifest): ReplayContext {
  need(manifest.contractVersion === 'aw-hil.exam-archive-manifest/1' && manifest.runId === runId
    && manifest.productionAccepted === false && SHA.test(manifest.sealSha256), '清单身份或封存摘要无效')
  const archive = row(manifest.archive, '清单缺少归档'), frozen = row(archive.frozen, '清单缺少冻结版本')
  need(archive.contractVersion === 'aw-hil.exam-archive/1' && archive.runId === runId && archive.productionAccepted === false
    && frozen.runId === runId && frozen.contractVersion === 'aw-hil.exam-run/2'
    && typeof archive.frozenSha256 === 'string' && SHA.test(archive.frozenSha256), '归档 / 冻结版本身份不符')
  const refs = list(archive.frames, '缺少封存帧引用').map((value, index, values) => {
    const ref = row(value, '封存帧引用无效')
    need(integer(ref.frameId) && typeof ref.sha256 === 'string' && SHA.test(ref.sha256)
      && (index === 0 || ref.frameId === ((values[index - 1] as Row).frameId as number) + 1), '封存帧号不连续或摘要引用无效')
    return { frameId: ref.frameId, sha256: ref.sha256 }
  })
  need(integer(frozen.frameCount) && frozen.frameCount > 0 && frozen.frameCount <= 12000 && integer(manifest.frameCount)
    && manifest.frameCount <= frozen.frameCount && refs.length === manifest.frameCount && refs.length > 0, '封存帧数无效、超出冻结范围或为空')
  const safety = row(frozen.safetyObservation, '缺少冻结安全来源'), geometry = row(safety.geometry, '缺少冻结几何策略')
  need(safety.contractVersion === 'aw-hil.safety-plan/2' && Array.isArray(safety.roster)
    && Array.isArray(safety.expectedSources) && Array.isArray(geometry.expectedPairs), '冻结观测清单不完整')
  const scenario = row(frozen.scenario, '缺少冻结场景')
  const testedIds = frozen.testedVehicleIds === undefined
    ? list(scenario.actors, '缺少冻结Actor').map(value => row(value, '冻结Actor无效')).filter(value => value.role === 'ego').map(value => value.id)
    : list(frozen.testedVehicleIds, '被测车辆清单无效')
  need(testedIds.length > 0 && testedIds.length <= 4 && testedIds.every(text) && new Set(testedIds).size === testedIds.length, '被测车辆身份无效')
  const result = row(archive.result, '缺少实际封存终态')
  need(result.runId === runId && ['completed', 'failed', 'stopped', 'blocked'].includes(String(result.status)), '归档终态身份无效')
  need(result.status !== 'completed' || refs.length === frozen.frameCount, '完成终态缺少冻结帧，不能当作完整回放')
  const application = result.determinismEvidence == null ? {} : row(result.determinismEvidence, '确定性应用证据无效')
  const clock = application.clock == null ? {} : row(application.clock, '原生时钟证据无效')
  const step = finite(clock.fixedDeltaSeconds) && clock.fixedDeltaSeconds > 0 ? clock.fixedDeltaSeconds : null
  return { runId, seal: manifest.sealSha256, frozenSha256: archive.frozenSha256, refs, safety, testedIds: testedIds as string[], step }
}

function hull(points: Array<{ x: number; y: number }>) {
  const sorted = points.sort((a, b) => a.x - b.x || a.y - b.y)
  const cross = (a: typeof points[number], b: typeof points[number], c: typeof points[number]) => (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x)
  const half = (input: typeof points) => { const values: typeof points = []; for (const p of input) { while (values.length >= 2 && cross(values[values.length - 2]!, values[values.length - 1]!, p) <= 0) values.pop(); values.push(p) }; return values }
  const a = half(sorted), b = half([...sorted].reverse()); a.pop(); b.pop(); return [...a, ...b]
}
function nativeBox(value: unknown, id: string, frame: Row): ReplayActor {
  const box = row(value, '缺少参与者原生OBB')
  need(box.schemaVersion === 'aw-hil.native-obb/1' && box.actorId === id && box.worldId === frame.worldId
    && box.frameId === frame.frameId && box.simTimeSec === frame.simTimeSec
    && box.source === 'carla-native-snapshot.find' && integer(box.nativeActorId) && box.nativeActorId > 0, '原生OBB来源或身份不符')
  const center = vector(box.center), halfExtents = vector(box.halfExtents), axes = list(box.axes, '缺少原生OBB轴').map(vector)
  need(axes.length === 3 && Object.values(halfExtents).every(value => value > 0)
    && axes.every(axis => Math.abs(Math.hypot(axis.x, axis.y, axis.z) - 1) < 1e-4)
    && Math.abs(axes[0]!.x * axes[1]!.x + axes[0]!.y * axes[1]!.y + axes[0]!.z * axes[1]!.z) < 1e-4
    && Math.abs(axes[0]!.x * axes[2]!.x + axes[0]!.y * axes[2]!.y + axes[0]!.z * axes[2]!.z) < 1e-4
    && Math.abs(axes[1]!.x * axes[2]!.x + axes[1]!.y * axes[2]!.y + axes[1]!.z * axes[2]!.z) < 1e-4, '原生OBB尺寸或轴无效')
  const points: Array<{ x: number; y: number }> = []
  for (const a of [-1, 1]) for (const b of [-1, 1]) for (const c of [-1, 1]) {
    points.push({ x: center.x + a * halfExtents.x * axes[0]!.x + b * halfExtents.y * axes[1]!.x + c * halfExtents.z * axes[2]!.x,
      y: center.y + a * halfExtents.x * axes[0]!.y + b * halfExtents.y * axes[1]!.y + c * halfExtents.z * axes[2]!.y })
  }
  return { id, nativeId: box.nativeActorId, center, halfExtents, axes, polygon: hull(points), origin: null, yawRad: null }
}

export function replayPage(context: ReplayContext, page: ExamArchivePage, expectedOffset?: number): ReplayFrame[] {
  need(page.contractVersion === 'aw-hil.exam-archive-page/1' && page.runId === context.runId && page.sealSha256 === context.seal
    && page.productionAccepted === false && page.frameCount === context.refs.length && integer(page.offset)
    && (expectedOffset === undefined || page.offset === expectedOffset) && integer(page.nextOffset) && typeof page.done === 'boolean'
    && Array.isArray(page.timeline) && page.timeline.length > 0 && page.timeline.length <= 8
    && page.nextOffset === page.offset + page.timeline.length && page.nextOffset <= page.frameCount
    && page.done === (page.nextOffset === page.frameCount), '分页Run / seal / 游标 / 数量不符')
  const sourcePlan = (context.safety.expectedSources as unknown[]).map(value => row(value, '冻结来源无效'))
  const pairPlan = (row(context.safety.geometry, '缺少冻结几何策略').expectedPairs as unknown[]).map(value => row(value, '冻结几何组无效'))
  const frames = page.timeline.map((value, n): ReplayFrame => {
    const frame = row(value, '缺少帧原件'), index = page.offset + n, ref = context.refs[index]!
    need(frame.contractVersion === 'aw-hil.exam-evidence-frame/1' && frame.runId === context.runId && frame.frameId === ref.frameId
      && finite(frame.simTimeSec) && frame.simTimeSec >= 0 && typeof frame.worldId === 'string' && /^[0-9]+$/.test(frame.worldId), '原帧与封存frameRef不符')
    const vehicles = list(frame.vehicles, '缺少本帧被测车辆').map(value => row(value, '车辆帧无效'))
    need(vehicles.length === context.testedIds.length && same(vehicles.map(value => value.vehicleId).sort(), [...context.testedIds].sort()), '被测车辆清单不符')
    const actors = new Map<string, ReplayActor>(), events = new Map<string, ReplayEvent>(), overlaps: ReplayFrame['overlaps'] = []
    const checkpointRows: ReplayFrame['checkpoints'] = []
    const insert = (actor: ReplayActor) => { const previous = actors.get(actor.id); need(!previous || same(previous.center, actor.center)
      && same(previous.halfExtents, actor.halfExtents) && same(previous.axes, actor.axes) && previous.nativeId === actor.nativeId,
    '同一参与者的原生OBB互相矛盾'); actors.set(actor.id, previous || actor) }
    const nativeEvents = (values: unknown[], kind: string) => {
      for (const raw of values) {
        const anomaly = row(raw, '事件诊断无效'), event = row(anomaly.event ?? raw, '原生事件无效')
        if (event.contractVersion !== 'aw-hil.safety-event/1') continue
        need(text(event.sourceId) && sourcePlan.some(source => source.kind === 'collision' && source.sourceId === event.sourceId)
          && integer(event.frameId) && event.frameId <= (frame.frameId as number) && finite(event.simTimeSec), '事件来源或发生帧无效')
        const channel = event.channelDelivery == null ? {} : row(event.channelDelivery, '事件交付记录无效')
        const disposition = String(channel.disposition ?? anomaly.kind ?? kind)
        const recordedReceive = channel.receivedAtFrameId ?? anomaly.receivedAtFrameId ?? null
        need(recordedReceive === null || integer(recordedReceive) && recordedReceive <= (frame.frameId as number), '事件接收帧超出当前归档帧')
        const received = ['delivered', 'late'].includes(disposition) ? recordedReceive : null
        const positive = ['delivered', 'late'].includes(disposition) && received !== null
        const id = `${event.sourceId}:${event.sequence}:${disposition}:${event.frameId}:${received}`
        events.set(id, { id, kind: disposition, sourceId: event.sourceId, eventFrameId: event.frameId,
          receivedAtFrameId: received as number | null, eventSimTimeSec: event.simTimeSec,
          receivedAtSimTimeSec: received === frame.frameId ? frame.simTimeSec as number : null,
          detail: `${positive ? received! > event.frameId ? '真实迟到交付' : '真实交付' : '诊断，非已交付正事件（记录帧 ' + frame.frameId + '）'} · 原生对象 ${String(event.actorId)} → ${String(event.otherActorId)}`, positive })
      }
    }
    for (const vehicle of vehicles) {
      const id = vehicle.vehicleId as string, truth = row(vehicle.groundTruth, '缺少评价真值帧')
      identity(truth, context, frame, id)
      const coverage = row(truth.coverage, '缺少原生覆盖'), geometry = row(coverage.geometry, '缺少原生几何帧')
      identity(geometry, context, frame, id)
      need(geometry.contractVersion === 'aw-hil.safety-observation/2' && geometry.worldId === frame.worldId
        && geometry.complete === true && geometry.source === 'carla-native-snapshot.find', '几何观测缺失或来源无效')
      const expected = pairPlan.filter(pair => pair.egoActorId === id)
      need(same(geometry.expectedPairs, expected), '几何组与冻结清单不符')
      const receipt = row(geometry.frameReceipt, '缺少逐帧收齐回执'); identity(receipt, context, frame, id)
      const expectedSources = [...sourcePlan.filter(source => source.kind !== 'collision').map(source => source.sourceId), ...expected.map(pair => pair.sourceId)]
      need(receipt.contractVersion === 'aw-hil.safety-frame-receipt/2' && same(receipt.expectedSources, expectedSources)
        && receipt.complete === true && receipt.receivedCount === expectedSources.length
        && same(receipt.missingSources, []) && same(geometry.missingSources, []), '冻结必到来源未收齐，不能跳帧播放')
      const ego = nativeBox(geometry.egoBox, id, frame), egoTruth = row(truth.ego, '缺少主车原生姿态')
      ego.origin = vector(egoTruth.position)
      const orientation = row(egoTruth.orientation, '缺少主车原生姿态')
      need(finite(orientation.yaw), '主车原生航向无效'); ego.yawRad = orientation.yaw
      insert(ego)
      const observed = list(geometry.overlaps, '缺少原生几何组帧').map(value => row(value, '几何组帧无效'))
      need(observed.length === expected.length && new Set(observed.map(pair => pair.sourceId)).size === expected.length, '几何组缺帧或重复')
      for (const pair of observed) {
        const frozenPair = expected.find(value => value.sourceId === pair.sourceId)
        need(frozenPair && pair.egoActorId === frozenPair.egoActorId && pair.participantActorId === frozenPair.participantActorId
          && pair.frameId === frame.frameId && pair.simTimeSec === frame.simTimeSec && typeof pair.overlap === 'boolean'
          && pair.status === (pair.overlap ? 'overlap' : 'separated') && finite(pair.signedGapM), '原生几何组与冻结身份不符')
        const pairEgo = nativeBox(pair.egoBox, id, frame); insert(pairEgo)
        insert(nativeBox(pair.participantBox, pair.participantActorId as string, frame))
        overlaps.push({ sourceId: pair.sourceId as string, overlap: pair.overlap, signedGapM: pair.signedGapM })
        if (pair.overlap) {
          const key = `geometry:${String(pair.sourceId)}`
          events.set(key, { id: key, kind: 'geometry-overlap', sourceId: pair.sourceId as string, eventFrameId: frame.frameId as number,
            receivedAtFrameId: frame.frameId as number, eventSimTimeSec: frame.simTimeSec as number, receivedAtSimTimeSec: frame.simTimeSec as number,
            detail: '原生包围盒重叠', positive: true })
        }
      }
      const collision = row(coverage.collision, '缺少原生事件诊断'), callback = row(collision.receipt, '缺少事件收据')
      identity(callback, context, frame, id)
      nativeEvents(list(truth.collisions, '缺少原生事件列表'), 'delivered')
      nativeEvents(list(callback.anomalies, '缺少原生事件诊断列表'), 'diagnostic')
      const sources = list(geometry.sources, '缺少观测来源').map(value => row(value, '观测来源无效'))
      need(sources.length === sourcePlan.length && new Set(sources.map(source => source.sourceId)).size === sourcePlan.length,
        '观测来源缺失或重复，不能由收齐数量反推')
      for (const source of sources) {
        const declared = sourcePlan.find(value => value.sourceId === source.sourceId)
        need(declared && ['kind', 'sourceClass', 'participantId', 'eventId'].every(key => declared[key] === undefined || source[key] === declared[key])
          && source.frameId === frame.frameId && source.simTimeSec === frame.simTimeSec && source.status === 'observed', '来源身份 / 帧 / 观测状态与冻结清单不符')
        if (source.kind !== 'collision' || source.status !== 'observed') continue
        const observation = row(source.observation, '原生事件来源无观测')
        const actor = actors.get(source.participantId as string)
        need(!actor || observation.nativeActorId === actor.nativeId, '事件来源绑定与原生OBB对象不符')
        nativeEvents(list(observation.events, '原生事件列表无效'), 'delivered')
        const sourceCallback = row(observation.callbackReceipt, '原生来源回执无效')
        nativeEvents(list(sourceCallback.anomalies, '原生来源诊断无效'), 'diagnostic')
      }
    }
    if (frame.safetyVerdictCheckpoint !== undefined) {
      const checkpoint = row(frame.safetyVerdictCheckpoint, '检查点无效'); identity(checkpoint, context, frame)
      need(checkpoint.contractVersion === 'aw-hil.safety-verdict-checkpoint/1' && checkpoint.final === false, '检查点不能冒充最终判定')
      const checkpoints = list(checkpoint.vehicles, '缺少检查点车辆').map(value => row(value, '检查点车辆无效'))
      need(same(checkpoints.map(value => value.vehicleId).sort(), [...context.testedIds].sort()), '检查点车辆身份不符')
      for (const value of checkpoints) {
        need(['no-collision-observed', 'failed'].includes(String(value.collisionVerdict))
          && ['provisional-complete', 'pending', 'insufficient'].includes(String(value.evidenceStatus))
          && integer(value.observedEventCount) && integer(value.geometryContactCount), '检查点判定或计数无效')
        const reasons = list(value.evidenceReasons, '检查点完整性原因无效'); need(reasons.every(text), '检查点原因无效')
        const transition = value.transition == null ? null : row(value.transition, '判定转换无效')
        if (transition) {
          need(transition.frameId === frame.frameId && transition.simTimeSec === frame.simTimeSec
            && transition.from === 'no-collision-observed' && transition.to === 'failed', '判定转换帧无效')
          const key = `transition:${String(value.vehicleId)}`
          events.set(key, { id: key, kind: 'checkpoint-transition', sourceId: String(value.vehicleId), eventFrameId: frame.frameId as number,
            receivedAtFrameId: frame.frameId as number, eventSimTimeSec: frame.simTimeSec as number, receivedAtSimTimeSec: frame.simTimeSec as number,
            detail: '暂定无已观察碰撞 → failed（final=false）', positive: true })
        }
        checkpointRows.push({ vehicleId: value.vehicleId as string, collisionVerdict: value.collisionVerdict as string,
          evidenceStatus: value.evidenceStatus as string, observedEventCount: value.observedEventCount, geometryContactCount: value.geometryContactCount,
          reasons: reasons as string[], transition: transition !== null })
      }
    }
    return { index, frameId: frame.frameId as number, simTimeSec: frame.simTimeSec as number, worldId: frame.worldId,
      sha256: ref.sha256, actors: [...actors.values()], overlaps, events: [...events.values()], checkpoints: checkpointRows }
  })
  for (let i = 1; i < frames.length; i++) replayClock(context, frames[i - 1]!, frames[i]!)
  return frames
}

function replayClock(context: ReplayContext, previous: ReplayFrame, next: ReplayFrame) {
  const delta = next.simTimeSec - previous.simTimeSec
  need(previous.worldId === next.worldId && next.index === previous.index + 1 && next.frameId === previous.frameId + 1
    && delta > 0 && (context.step === null || Math.abs(delta - context.step) <= 1e-6), '相邻原生帧或仿真时钟不连续')
}

export type ReplayPageLoader = (runId: string, seal: string, offset: number, signal: AbortSignal) => Promise<ExamArchivePage>
export class ExamReplaySession {
  state: ReplayState = { context: null, frame: null, index: -1, busy: false, playing: false, error: '', frames: [], bookmarks: [] }
  private cache = new Map<number, ReplayFrame>()
  private epoch = 0
  private abort = new AbortController()
  private timer: ReturnType<typeof setTimeout> | null = null
  private anchor: ReplayFrame | null = null
  private disposed = false
  constructor(private loader: ReplayPageLoader, private notify: (state: ReplayState) => void) {}
  private publish() { this.state.frames = [...this.cache.values()].sort((a, b) => a.index - b.index); this.notify({ ...this.state, frames: [...this.state.frames], bookmarks: [...this.state.bookmarks] }) }
  private cancel() { this.epoch++; this.abort.abort(); this.abort = new AbortController(); if (this.timer !== null) clearTimeout(this.timer); this.timer = null }
  private accept(frames: ReplayFrame[]) {
    for (const frame of frames) {
      if (this.anchor) need(frame.worldId === this.anchor.worldId && (this.state.context!.step === null
        || Math.abs(frame.simTimeSec - this.anchor.simTimeSec - (frame.index - this.anchor.index) * this.state.context!.step!)
          <= Math.max(1e-6, Math.abs(frame.index - this.anchor.index) * 1e-8)), '跨页原生世界或时钟与既有原件不一致')
      else this.anchor = frame
      for (const adjacent of [this.cache.get(frame.index - 1), frames.find(value => value.index === frame.index - 1)])
        if (adjacent) replayClock(this.state.context!, adjacent, frame)
      if (this.cache.has(frame.index)) need(same(this.cache.get(frame.index), frame), '相同封存引用的帧内容发生变化')
      this.cache.set(frame.index, frame)
      if (frame.events.length && !this.state.bookmarks.some(value => value.index === frame.index)) {
        this.state.bookmarks.push({ index: frame.index, label: `帧 ${frame.frameId} · ${frame.events[0]!.kind}` })
        if (this.state.bookmarks.length > 256) this.state.bookmarks.shift()
      }
    }
    while (this.cache.size > 32) this.cache.delete(this.cache.keys().next().value!)
  }
  attach(runId: string, manifest: ExamArchiveManifest, initialPage: ExamArchivePage) {
    this.cancel(); this.cache.clear(); this.anchor = null; this.state = { context: null, frame: null, index: -1, busy: false, playing: false, error: '', frames: [], bookmarks: [] }
    if (this.disposed) return
    try {
      this.state.context = replayContext(runId, manifest)
      const frames = replayPage(this.state.context, initialPage); this.accept(frames)
      this.state.frame = frames[0]!; this.state.index = frames[0]!.index
    } catch (error) { this.fail(error) }
    this.publish()
  }
  private fail(error: unknown) { this.cancel(); this.state.playing = false; this.state.busy = false; this.state.frame = null; this.state.error = error instanceof Error ? error.message : '封存回放阻断'; this.cache.clear(); this.anchor = null; this.state.bookmarks = [] }
  private async load(index: number, epoch: number) {
    const context = this.state.context!; need(integer(index) && index < context.refs.length, '定位帧超出封存范围')
    if (this.cache.has(index)) return this.cache.get(index)!
    const page = await this.loader(context.runId, context.seal, index, this.abort.signal)
    if (epoch !== this.epoch || this.disposed) return null
    const frames = replayPage(context, page, index); this.accept(frames); return this.cache.get(index)!
  }
  async seek(index: number) {
    if (!this.state.context || this.state.error || this.disposed) return
    this.cancel(); const epoch = this.epoch; this.state.playing = false; this.state.busy = true; this.state.frame = null; this.publish()
    try {
      const frame = await this.load(index, epoch)
      if (epoch !== this.epoch || !frame || this.disposed) return
      this.state.frame = frame; this.state.index = index; this.state.busy = false; this.publish()
    } catch (error) { if (epoch === this.epoch && !this.disposed) { this.fail(error); this.publish() } }
  }
  pause() { this.cancel(); this.state.playing = false; this.state.busy = false; this.publish() }
  play() {
    if (!this.state.context || !this.state.frame || this.state.error || this.disposed || this.state.playing) return
    this.cancel(); this.state.playing = true; this.publish(); void this.next(this.epoch)
  }
  private async next(epoch: number) {
    const current = this.state.frame!, context = this.state.context!
    if (current.index + 1 >= context.refs.length) { this.pause(); return }
    this.state.busy = !this.cache.has(current.index + 1); this.publish()
    try {
      const frame = await this.load(current.index + 1, epoch)
      if (epoch !== this.epoch || !frame || this.disposed) return
      replayClock(context, current, frame); this.state.busy = false; this.publish()
      this.timer = setTimeout(() => {
        if (epoch !== this.epoch || this.disposed) return
        this.state.frame = frame; this.state.index = frame.index; this.publish(); void this.next(epoch)
      }, (frame.simTimeSec - current.simTimeSec) * 1000)
    } catch (error) { if (epoch === this.epoch && !this.disposed) { this.fail(error); this.publish() } }
  }
  async nextEvent() {
    if (!this.state.context || this.state.error || this.disposed) return
    this.cancel(); const epoch = this.epoch; this.state.playing = false; this.state.busy = true; this.publish()
    try {
      for (let index = this.state.index + 1; index < this.state.context.refs.length; index++) {
        const frame = await this.load(index, epoch)
        if (epoch !== this.epoch || !frame || this.disposed) return
        if (frame.events.length) { this.state.frame = frame; this.state.index = index; break }
      }
      this.state.busy = false; this.publish()
    } catch (error) { if (epoch === this.epoch && !this.disposed) { this.fail(error); this.publish() } }
  }
  dispose() { this.cancel(); this.disposed = true; this.cache.clear(); this.anchor = null; this.state.frame = null; this.state.frames = []; this.state.bookmarks = []; this.state.playing = false; this.state.busy = false }
}
