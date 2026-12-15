import type { LiveObject } from '../models/merge'
import { engineHeaders } from './engineHeaders'
import { sameGatewaySource, type GatewaySource } from './engineGateway'

export type ParticipantKind = 'traffic' | 'pedestrians'
export interface TrafficPlan {
  kind: 'traffic'; count: number; distanceM: number; spacingM: number; speedKmh: number; blueprint: string
}
export interface PedestrianStep { durationS: number; speedMps: number; headingDeg: number }
export interface PedestrianPlan {
  kind: 'pedestrians'; count: number; distanceM: number; spacingM: number; lateralM: number; blueprint: string; steps: PedestrianStep[]
}
export type ParticipantPlan = TrafficPlan | PedestrianPlan
export interface ParticipantBatch {
  planId: string; requestId: string; lastRequestId: string; kind: ParticipantKind
  state: 'running' | 'completed' | 'stopped' | 'failed' | 'source_changed'
  actorIds: number[]; spawned: number; requested: number; stepIndex: number | null; error: string | null
}
export interface ParticipantObservation {
  ok: true; gatewayId: string; source: GatewaySource; plans: ParticipantBatch[]
  capabilities: { traffic: boolean; pedestrians: boolean }; planId?: string
}
export interface ParticipantGateway { gatewayId: string; source: GatewaySource }
export class ParticipantNotSubmitted extends Error {}
const object = (value: unknown): value is LiveObject => !!value && typeof value === 'object' && !Array.isArray(value)
const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value)
const integer = (value: unknown): value is number => finite(value) && Number.isSafeInteger(value) && value >= 0
const uuid = (value: unknown): value is string => typeof value === 'string' && /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(value)
const validWorld = (value: unknown): value is string => typeof value === 'string' && /^(?:0|[1-9][0-9]{0,19})$/.test(value)
  && (value.length < 20 || value <= '18446744073709551615')
export function parseParticipantObservation(value: unknown): ParticipantObservation {
  if (!object(value) || value.ok !== true || !uuid(value.gatewayId) || !object(value.source)
    || !validWorld(value.source.worldId) || !integer(value.source.egoId)
    || !(value.source.cameraId === null || integer(value.source.cameraId)) || !object(value.capabilities)
    || typeof value.capabilities.traffic !== 'boolean' || typeof value.capabilities.pedestrians !== 'boolean'
    || !Array.isArray(value.plans) || value.plans.length > 128) throw new Error('交通与行人网关响应缺少可核验的来源或能力')
  for (const plan of value.plans) {
    if (!object(plan) || !uuid(plan.planId) || !uuid(plan.requestId) || !uuid(plan.lastRequestId)
      || plan.planId !== plan.requestId || !['traffic', 'pedestrians'].includes(plan.kind)
      || !['running', 'completed', 'stopped', 'failed', 'source_changed'].includes(plan.state)
      || !Array.isArray(plan.actorIds) || plan.actorIds.length > 20 || !plan.actorIds.every(integer)
      || new Set(plan.actorIds).size !== plan.actorIds.length || !integer(plan.spawned) || !integer(plan.requested)
      || plan.spawned > plan.requested || plan.requested < 1 || plan.requested > (plan.kind === 'traffic' ? 20 : 12)
      || plan.actorIds.length > plan.spawned || !(plan.stepIndex === null || integer(plan.stepIndex))
      || !(plan.error === null || typeof plan.error === 'string')) throw new Error('参与者批次回执无效，未接受执行状态')
  }
  if (value.planId !== undefined && !uuid(value.planId)) throw new Error('参与者操作回执缺少有效批次ID')
  return value as ParticipantObservation
}
export function validateParticipantPlan(plan: ParticipantPlan): string[] {
  const errors: string[] = []
  const range = (value: unknown, min: number, max: number, label: string, whole = false) => {
    if (!finite(value) || value < min || value > max || whole && !Number.isInteger(value)) errors.push(`${label}需为${min}–${max}${whole ? '的整数' : ''}`)
  }
  range(plan.count, 1, plan.kind === 'traffic' ? 20 : 12, '数量', true)
  range(plan.distanceM, 5, 150, '投放距离（m）')
  range(plan.spacingM, plan.kind === 'traffic' ? 3 : 1, plan.kind === 'traffic' ? 30 : 20, '间距（m）')
  const pattern = plan.kind === 'traffic' ? /^vehicle\.[a-zA-Z0-9_.-]+$/ : /^walker\.pedestrian\.[a-zA-Z0-9_-]+$/
  if (typeof plan.blueprint !== 'string' || plan.blueprint.length > 128 || !pattern.test(plan.blueprint)) errors.push('蓝图需填写对应类型的精确ID，不能使用通配符')
  if (plan.kind === 'traffic') range(plan.speedKmh, 1, 60, '目标速度（km/h）')
  else {
    range(plan.lateralM, -15, 15, '横向偏移（m）')
    if (!Array.isArray(plan.steps) || plan.steps.length < 1 || plan.steps.length > 12) errors.push('行人剧本需包含1–12段')
    else plan.steps.forEach((step, index) => {
      range(step.durationS, .2, 60, `第${index + 1}段时长（s）`)
      range(step.speedMps, 0, 4, `第${index + 1}段速度（m/s）`)
      range(step.headingDeg, -180, 180, `第${index + 1}段方向（°）`)
    })
  }
  return errors
}
export interface ParticipantBlueprints { vehicle: string[]; pedestrian: string[] }
const blueprintIds = (value: unknown): string[] => {
  if (!Array.isArray(value) || value.length > 512 || !value.every(id => typeof id === 'string' && id.length > 0 && id.length <= 128))
    throw new Error('蓝图清单无效')
  return value
}
async function blueprints(signal?: AbortSignal): Promise<ParticipantBlueprints> {
  const controller = new AbortController(), abort = () => controller.abort()
  if (signal?.aborted) controller.abort()
  else signal?.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(abort, 8000)
  try {
    const result = await fetch('/engine-api/scenario/participants/blueprints', { signal: controller.signal, cache: 'no-store' })
    if (!result.ok) throw new Error(`蓝图清单读取失败（HTTP ${result.status}）`)
    const body: unknown = await result.json()
    if (!object(body) || body.ok !== true) throw new Error('蓝图清单响应无效')
    return { vehicle: blueprintIds(body.vehicle), pedestrian: blueprintIds(body.pedestrian) }
  } finally { clearTimeout(timer); signal?.removeEventListener('abort', abort) }
}
const unavailable = '当前引擎网关尚未提供交通与行人控制，请更新网关后刷新；草稿已保留。'
async function request(path = '', init: RequestInit = {}, signal?: AbortSignal): Promise<ParticipantObservation> {
  const controller = new AbortController(), abort = () => controller.abort()
  if (signal?.aborted) controller.abort()
  else signal?.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(abort, 8000)
  try {
    const result = await fetch(`/engine-api/scenario/participants${path}`, { ...init, signal: controller.signal, cache: 'no-store',
      headers: engineHeaders(init) })
    const raw = await result.text()
    let body: unknown
    try { body = JSON.parse(raw) } catch { body = null }
    if (controller.signal.aborted) throw new DOMException('Aborted', 'AbortError')
    if ([404, 405].includes(result.status)) throw new ParticipantNotSubmitted(unavailable)
    if (!result.ok || object(body) && body.ok === false) {
      const reason = object(body) && [body.error, body.message, body.detail].find(item => typeof item === 'string')
      const message = typeof reason === 'string' ? reason : `交通与行人接口读取失败（HTTP ${result.status}）`
      const rejected = result.status === 422 || result.status === 409 && object(body) && body.ok === false
        && ['mutation_busy', 'safety_latched', 'participant_conflict', 'source_changed', 'invalid_owner'].includes(body.code)
      throw rejected ? new ParticipantNotSubmitted(message) : new Error(message)
    }
    return parseParticipantObservation(body)
  } catch (cause) {
    if (controller.signal.aborted && !signal?.aborted) throw new Error('交通与行人请求超时；执行结果需只读对账，不会自动重发。')
    throw cause
  } finally { clearTimeout(timer); signal?.removeEventListener('abort', abort) }
}
let writing = false
async function command(action: 'apply' | 'stop', requestId: string, expectedGateway: ParticipantGateway,
  value: ParticipantPlan | string, signal?: AbortSignal) {
  if (writing) throw new ParticipantNotSubmitted('上一项参与者操作仍在处理，未排队或重复发送。')
  if (!uuid(requestId) || !uuid(expectedGateway.gatewayId)) throw new ParticipantNotSubmitted('操作缺少有效请求ID或网关实例。')
  if (action === 'apply') {
    const errors = validateParticipantPlan(value as ParticipantPlan)
    if (errors.length) throw new ParticipantNotSubmitted(errors.join('；'))
  } else if (!uuid(value)) throw new ParticipantNotSubmitted('清理操作缺少有效批次ID。')
  writing = true
  try {
    let observed: ParticipantObservation
    try {
      observed = await request('', {}, signal)
      if (signal?.aborted) throw new DOMException('Aborted', 'AbortError')
      if (observed.gatewayId !== expectedGateway.gatewayId || !sameGatewaySource(observed.source, expectedGateway.source)) throw new Error('网关或世界来源已变化，请刷新后重新核对。')
      if (action === 'apply' && !observed.capabilities[(value as ParticipantPlan).kind]) throw new Error('当前网关尚未提供此类参与者执行能力。')
      if (action === 'stop' && !observed.plans.some(item => item.planId === value && item.actorIds.length > 0)) throw new Error('该批次已无可清理的已确认Actor，请刷新确认。')
    } catch (cause) { throw new ParticipantNotSubmitted(cause instanceof Error ? cause.message : String(cause)) }
    const payload = { requestId, expectedGateway, ...(action === 'apply' ? { plan: value } : { planId: value }) }
    const result = await request(`/${action}`, { method: 'POST', body: JSON.stringify(payload) }, signal)
    if (result.gatewayId !== expectedGateway.gatewayId || !sameGatewaySource(result.source, expectedGateway.source)) throw new Error('执行响应来源不符，结果未知；请只读对账。')
    const expectedPlan = action === 'apply' ? requestId : value
    if (result.planId !== expectedPlan || !result.plans.some(item => item.planId === expectedPlan && item.lastRequestId === requestId)) throw new Error('执行回执与请求不符，结果未知；请只读对账。')
    return result
  } finally { writing = false }
}
export const carlaParticipantsApi = {
  observe: (signal?: AbortSignal) => request('', {}, signal),
  blueprints: (signal?: AbortSignal) => blueprints(signal),
  apply: (requestId: string, expectedGateway: ParticipantGateway, plan: ParticipantPlan, signal?: AbortSignal) => command('apply', requestId, expectedGateway, plan, signal),
  stop: (requestId: string, expectedGateway: ParticipantGateway, planId: string, signal?: AbortSignal) => command('stop', requestId, expectedGateway, planId, signal),
}
