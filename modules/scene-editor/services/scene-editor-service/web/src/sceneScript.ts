/** Deterministic scene events and pass/fail intent. No engine side effects. */
import { normalizePoint, type SceneActor, type ScenePoint } from './sceneDocument'

export type ScriptTemplate = 'overtaking' | 'red-light-stop' | 'cut-in' | 'pedestrian-crossing' | 'custom'
export interface ScriptLane { roadId: string; laneId: number }
export interface StopLine { id: string; name: string; signalActorId: string; start: ScenePoint; end: ScenePoint; approachYawDeg: number }
export interface ScriptTrigger {
  type: 'time' | 'distance' | 'distance-to-line' | 'speed' | 'after-event'
  value: number; comparison: 'at-least' | 'at-most'; actorId?: string; targetId?: string; stopLineId?: string; eventId?: string
}
export interface ScriptAction {
  type: 'set-speed' | 'follow-route' | 'change-lane' | 'signal-state' | 'hold'
  speedMps?: number; accelerationMps2?: number; targetLane?: ScriptLane; signalState?: 'red' | 'yellow' | 'green'
}
export interface ScriptEvent { id: string; name: string; actorId: string; trigger: ScriptTrigger; action: ScriptAction; durationS: number }
export interface OvertakingGoal {
  triggerDistanceM: number; earliestLaneChangeS: number; targetLane: ScriptLane; maxAccelerationMps2: number; completionGapM: number
  returnToOriginLane?: boolean
}
export type ScriptMetric = 'collision-count' | 'red-light-violations' | 'stop-before-line' | 'minimum-gap' | 'maximum-deceleration' | 'overtaking-time'
export interface ScriptEvaluation {
  id: string; metric: ScriptMetric; actorId: string; targetId?: string; stopLineId?: string
  comparison: 'at-least' | 'at-most'; threshold: number; required: boolean; overtaking?: OvertakingGoal
}
export interface SceneScript {
  schemaVersion: 'aw-hil.scene-script/1'; template: ScriptTemplate; stopLines: StopLine[]; events: ScriptEvent[]; evaluations: ScriptEvaluation[]
}
export const scriptTemplates: Record<ScriptTemplate, string> = { overtaking: '超车', 'red-light-stop': '路口红灯急停', 'cut-in': '车辆加塞', 'pedestrian-crossing': '行人横穿', custom: '自定义剧本' }
export const scriptMetrics: Record<ScriptMetric, { label: string; unit: string }> = {
  'collision-count': { label: '碰撞次数', unit: '次' }, 'red-light-violations': { label: '闯红灯次数', unit: '次' },
  'stop-before-line': { label: '停止线前停车距离上限', unit: 'm' }, 'minimum-gap': { label: '最小净间距', unit: 'm' },
  'maximum-deceleration': { label: '最大减速度', unit: 'm/s²' }, 'overtaking-time': { label: '超车完成时间', unit: 's' },
}
function need(valid: unknown, message: string): asserts valid { if (!valid) throw new Error('剧本：' + message) }
function obj(value: unknown, allowed: string[]): Record<string, any> {
  need(value !== null && typeof value === 'object' && !Array.isArray(value), '字段须为对象')
  need(Object.keys(value).every(k => allowed.includes(k)), '包含不支持的字段')
  return value as Record<string, any>
}
function id(value: unknown): string { need(typeof value === 'string' && /^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/.test(value), '编号无效'); return value }
function label(value: unknown): string { need(typeof value === 'string' && /\S/u.test(value) && [...value].length <= 256 && !/\p{Surrogate}/u.test(value), '名称无效'); return value }
function num(value: unknown, min = 0, max = 1e6): number { need(typeof value === 'number' && Number.isFinite(value) && value >= min && value <= max, '数值超限或无效'); return value }
function choice<T extends string>(value: unknown, allowed: readonly T[]): T { need(typeof value === 'string' && allowed.includes(value as T), '枚举值无效'); return value as T }
function arr(value: unknown, max: number): unknown[] { need(Array.isArray(value) && value.length <= max, '列表无效或超限'); return value }
function lane(value: unknown): ScriptLane {
  const v = obj(value, ['roadId', 'laneId']), laneId = num(v.laneId, -1000, 1000)
  need(Number.isInteger(laneId) && laneId !== 0, '目标车道不能为0且须为整数'); return { roadId: id(v.roadId), laneId }
}
function fields(value: Record<string, any>, names: string[], expected: string[]) {
  const actual = names.filter(k => value[k] !== undefined && value[k] !== null)
  need(actual.length === expected.length && expected.every(k => actual.includes(k)), '动作或触发字段不完整或包含不适用参数')
}
export function normalizeScriptTrigger(value: unknown): ScriptTrigger {
  const v = obj(value, ['type', 'value', 'comparison', 'actorId', 'targetId', 'stopLineId', 'eventId'])
  const type = choice(v.type, ['time', 'distance', 'distance-to-line', 'speed', 'after-event'] as const)
  fields(v, ['actorId', 'targetId', 'stopLineId', 'eventId'], { time: [], distance: ['actorId', 'targetId'], 'distance-to-line': ['actorId', 'stopLineId'], speed: ['actorId'], 'after-event': ['eventId'] }[type])
  const trigger: ScriptTrigger = { type, value: num(v.value, 0, type === 'speed' ? 60 : 1e6), comparison: choice(v.comparison, ['at-least', 'at-most']) }
  for (const k of ['actorId', 'targetId', 'stopLineId', 'eventId'] as const) if (v[k] !== undefined && v[k] !== null) trigger[k] = id(v[k])
  need(type !== 'distance' || trigger.actorId !== trigger.targetId, '距离触发不能引用自身')
  need(type !== 'after-event' || trigger.comparison === 'at-least', '事件依赖须等待前置完成')
  return trigger
}
export function normalizeScriptAction(value: unknown): ScriptAction {
  const v = obj(value, ['type', 'speedMps', 'accelerationMps2', 'targetLane', 'signalState'])
  const type = choice(v.type, ['set-speed', 'follow-route', 'change-lane', 'signal-state', 'hold'] as const)
  fields(v, ['speedMps', 'accelerationMps2', 'targetLane', 'signalState'], { 'set-speed': ['speedMps', 'accelerationMps2'], 'follow-route': ['speedMps', 'accelerationMps2'], 'change-lane': ['speedMps', 'accelerationMps2', 'targetLane'], 'signal-state': ['signalState'], hold: [] }[type])
  return { type, ...(v.speedMps == null ? {} : { speedMps: num(v.speedMps, 0, 60) }), ...(v.accelerationMps2 == null ? {} : { accelerationMps2: num(v.accelerationMps2, Number.MIN_VALUE, 30) }),
    ...(v.targetLane == null ? {} : { targetLane: lane(v.targetLane) }), ...(v.signalState == null ? {} : { signalState: choice(v.signalState, ['red', 'yellow', 'green'] as const) }) }
}
export function normalizeSceneScript(value: unknown): SceneScript {
  const v = obj(value, ['schemaVersion', 'template', 'stopLines', 'events', 'evaluations'])
  need(v.schemaVersion === 'aw-hil.scene-script/1', '不支持的剧本版本')
  const result: SceneScript = { schemaVersion: 'aw-hil.scene-script/1', template: choice(v.template, Object.keys(scriptTemplates) as ScriptTemplate[]),
    stopLines: arr(v.stopLines, 256).map(item => {
      const r = obj(item, ['id', 'name', 'signalActorId', 'start', 'end', 'approachYawDeg']), start = normalizePoint(r.start), end = normalizePoint(r.end), yaw = num(r.approachYawDeg, -180, 180)
      const dx = end.x - start.x, dy = end.y - start.y, length = Math.hypot(dx, dy)
      need(length >= .1 && length <= 100 && Math.abs(end.z - start.z) <= 2 && Math.abs((dx * Math.cos(yaw * Math.PI / 180) + dy * Math.sin(yaw * Math.PI / 180)) / length) <= .1, '停止线须为接近方向垂直的0.1–100米路面线段')
      return { id: id(r.id), name: label(r.name), signalActorId: id(r.signalActorId), start, end, approachYawDeg: yaw }
    }),
    events: arr(v.events, 1024).map(item => {
      const r = obj(item, ['id', 'name', 'actorId', 'trigger', 'action', 'durationS'])
      return { id: id(r.id), name: label(r.name), actorId: id(r.actorId), trigger: normalizeScriptTrigger(r.trigger), action: normalizeScriptAction(r.action), durationS: num(r.durationS, Number.MIN_VALUE, 86400) }
    }),
    evaluations: arr(v.evaluations, 256).map(item => {
      const r = obj(item, ['id', 'metric', 'actorId', 'targetId', 'stopLineId', 'comparison', 'threshold', 'required', 'overtaking'])
      const metric = choice(r.metric, Object.keys(scriptMetrics) as ScriptMetric[])
      need((['minimum-gap', 'overtaking-time'].includes(metric)) === (r.targetId != null), '间距/超车判定须指定参照参与者')
      need((['red-light-violations', 'stop-before-line'].includes(metric)) === (r.stopLineId != null), '红灯/停车判定须绑定停止线')
      need((metric === 'overtaking-time') === (r.overtaking != null), '超车判定须保存目标参数')
      need(typeof r.required === 'boolean', '判定是否必需须为布尔值')
      const rule: ScriptEvaluation = { id: id(r.id), metric, actorId: id(r.actorId), comparison: choice(r.comparison, ['at-least', 'at-most']), threshold: num(r.threshold), required: r.required }
      need(rule.comparison === (metric === 'minimum-gap' ? 'at-least' : 'at-most'), '判定方向与指标不符')
      need(!['collision-count', 'red-light-violations'].includes(metric) || Number.isInteger(rule.threshold), '计数阈值须为整数')
      if (r.targetId != null) rule.targetId = id(r.targetId)
      if (r.stopLineId != null) rule.stopLineId = id(r.stopLineId)
      if (r.overtaking != null) {
        const g = obj(r.overtaking, ['triggerDistanceM', 'earliestLaneChangeS', 'targetLane', 'maxAccelerationMps2', 'completionGapM', 'returnToOriginLane'])
        rule.overtaking = { triggerDistanceM: num(g.triggerDistanceM, Number.MIN_VALUE, 1000), earliestLaneChangeS: num(g.earliestLaneChangeS, 0, 86400), targetLane: lane(g.targetLane), maxAccelerationMps2: num(g.maxAccelerationMps2, Number.MIN_VALUE, 30), completionGapM: num(g.completionGapM, Number.MIN_VALUE, 100) }
        if (g.returnToOriginLane !== undefined) {
          need(typeof g.returnToOriginLane === 'boolean', '回原车道判定须为布尔值')
          rule.overtaking.returnToOriginLane = g.returnToOriginLane
        }
      }
      return rule
    }) }
  need(result.evaluations.length > 0, '至少需要一条判定规则')
  return result
}
export function scriptEvaluationRefs(script: SceneScript, actorId: string): string[] {
  return script.evaluations.filter(r => r.actorId === actorId || r.targetId === actorId).map(r => r.id)
}
export function validateScriptLinks(script: SceneScript, actors: readonly SceneActor[], duration: number) {
  const actorMap = new Map(actors.map(a => [a.id, a])), lines = new Map(script.stopLines.map(s => [s.id, s])), events = new Map(script.events.map(e => [e.id, e]))
  need(lines.size === script.stopLines.length && events.size === script.events.length && new Set(script.evaluations.map(r => r.id)).size === script.evaluations.length, '停止线、事件或判定编号重复')
  const actor = (aid: string) => { const a = actorMap.get(aid); need(a, '引用不存在的参与者：' + aid); return a }
  for (const s of script.stopLines) need(actor(s.signalActorId).kind === 'traffic-light', '停止线须绑定真实交通灯')
  for (const e of script.events) {
    const owner = actor(e.actorId), t = e.trigger, a = e.action
    need(owner.role !== 'ego', '主车由被测算法控制，剧本不能写主车驾驶动作')
    need(e.durationS <= duration && (!['time', 'after-event'].includes(t.type) || t.value <= duration), '事件时长/触发超限')
    need(t.type !== 'time' || t.comparison !== 'at-least' || t.value + e.durationS <= duration, '定时事件结束超过场景时长')
    if (t.actorId) actor(t.actorId)
    if (t.targetId) actor(t.targetId)
    if (t.stopLineId) need(lines.has(t.stopLineId), '触发引用不存在的停止线')
    if (t.eventId) need(events.has(t.eventId) && t.eventId !== e.id, '前置事件不存在或引用自身')
    need((a.type === 'signal-state') === (owner.kind === 'traffic-light'), '灯态动作只能且必须施加给交通灯')
    need(owner.kind !== 'obstacle' || a.type === 'hold', '障碍物只能保持静态')
    need(a.type !== 'change-lane' || owner.kind === 'vehicle', '仅车辆支持变道')
    need(!['follow-route', 'change-lane'].includes(a.type) || owner.route.length >= 2, '路线动作缺少至少两个路线点')
    need((a.speedMps || 0) <= (owner.kind === 'pedestrian' ? 3 : owner.kind === 'cyclist' ? 10 : 60), '参与者目标速度超限')
  }
  const done = new Set<string>()
  for (const e of script.events) {
    const chain = new Set<string>(); let current: string | undefined = e.id
    while (current && !done.has(current)) { need(!chain.has(current), '事件依赖形成循环'); chain.add(current); current = events.get(current)!.trigger.eventId }
    chain.forEach(eid => done.add(eid))
  }
  for (const r of script.evaluations) {
    const owner = actor(r.actorId)
    if (r.targetId) { const target = actor(r.targetId); need(target !== owner, '判定目标不能引用自身'); need(r.metric !== 'overtaking-time' || owner.role === 'ego' && target.kind === 'vehicle', '超车须判定算法主车与参照车辆') }
    if (r.stopLineId) need(lines.has(r.stopLineId), '判定引用不存在的停止线')
    need(!r.overtaking || r.overtaking.earliestLaneChangeS <= duration, '变道最早时间超过场景时长')
  }
  for (const a of actors) {
    need(!!a.assetDigest && /^[0-9a-f]{64}$/.test(a.assetDigest), '参与者须锁定精确原件摘要')
    need(a.evaluationRefs !== undefined && JSON.stringify([...a.evaluationRefs].sort()) === JSON.stringify(scriptEvaluationRefs(script, a.id).sort()), '参与者判定引用与规则不一致')
    need(!a.behaviors.length, '事件为唯一行为源，不能同时保留旧驾驶动作')
  }
}
export function describeScriptTrigger(t: ScriptTrigger, actors: readonly SceneActor[], events: readonly ScriptEvent[] = []) {
  const name = (id?: string) => actors.find(a => a.id === id)?.name || id || '未选对象', op = t.comparison === 'at-least' ? '≥' : '≤'
  if (t.type === 'time') return `仿真时间 ${op} ${t.value} s`
  if (t.type === 'after-event') return `${events.find(e => e.id === t.eventId)?.name || t.eventId} 完成后 ${t.value} s`
  if (t.type === 'distance') return `${name(t.actorId)} → ${name(t.targetId)} 净间距 ${op} ${t.value} m`
  if (t.type === 'distance-to-line') return `${name(t.actorId)} 距停止线 ${op} ${t.value} m`
  return `${name(t.actorId)} 速度 ${op} ${t.value} m/s`
}
