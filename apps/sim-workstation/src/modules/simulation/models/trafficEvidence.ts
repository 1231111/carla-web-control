import {
  checkTrafficDraws, readTrafficPlan, sameTraffic,
  type TrafficCleanup, type TrafficCoverage, type TrafficDraw, type TrafficFrame, type TrafficPreparation,
} from './trafficPlan'

export interface TrafficEvidenceInput {
  plan?: unknown
  planHash?: string
  decisions?: TrafficDraw[]
  preparation?: TrafficPreparation
  measurement?: TrafficFrame
  cleanup?: TrafficCleanup
  clockFrame?: number | null
  coverage?: TrafficCoverage
  stopped?: boolean
  pending?: boolean
  fleet?: boolean
}

const sha = (v: unknown) => typeof v === 'string' && /^[0-9a-f]{64}$/.test(v)
function requireEvidence(ok: unknown, message: string): asserts ok {
  if (!ok) throw new Error(message)
}
const count = (n: number, upper = Number.MAX_SAFE_INTEGER) => Number.isSafeInteger(n) && n >= 0 && n <= upper

/** Validate only what this page can cross-check. The archive service verifies the complete series and its hashes. */
export function readTrafficEvidence(input: TrafficEvidenceInput) {
  const { planHash, coverage: c, measurement: frame, preparation, cleanup, clockFrame, decisions, pending } = input
  const raw = input.plan ?? c?.plan
  if ((raw == null || Array.isArray(raw)) && !c && !preparation && !cleanup && !frame && !decisions) return
  const plan = readTrafficPlan(raw)
  const size = plan.actors.length
  if (pending) return { plan }
  if (planHash !== undefined) requireEvidence(sha(planHash), '交通计划摘要无效')
  if (decisions) checkTrafficDraws(plan, decisions)
  const ids = new Set<number>()
  const observations = [preparation, frame]
  for (const obs of observations) {
    if (!obs) continue
    requireEvidence(count(obs.frame) && Array.isArray(obs.actors) && obs.actors.length === size && obs.actors.every((a, i) => {
      const spec = plan.actors[i]
      return a?.id === spec.id && a.blueprint === spec.blueprint && a.category === spec.category && a.behavior === spec.behavior
        && count(a.actorId) && a.actorId > 0 && [a.x, a.y, a.z, a.yawDeg, a.speedMps].every(Number.isFinite)
        && Math.abs(a.yawDeg) <= 360 && a.speedMps >= 0 && a.speedMps <= 200 && !!a.control
    }), '原生交通身份或测量异常')
  }
  if (preparation) requireEvidence(count(preparation.preparationTicks, 30) && preparation.preparationTicks >= 5, '准备帧证据缺失')
  if (frame) requireEvidence(count(frame.step) && frame.step > 0 && frame.frame === clockFrame
    && (!preparation || frame.frame === preparation.frame + frame.step), '交通状态与原生帧未对齐')
  if (c) {
    requireEvidence(sameTraffic(plan, readTrafficPlan(c.plan)) && sha(c.planSha256) && (!planHash || c.planSha256 === planHash)
      && c.productionAccepted === false && c.actorCount === size && Array.isArray(c.actors) && c.actors.length === size
      && ['verified', 'partial', 'unverified'].includes(c.status) && c.selectedCount === c.actors.filter(a => a.selected).length
      && count(c.activeFrames, c.observedFrames) && (c.expectedFrames === null
        ? c.evidenceSha256 === null && !c.restored && !c.observedFrames && !frame
        : count(c.expectedFrames) && count(c.observedFrames, c.expectedFrames) && sha(c.evidenceSha256) && c.restored === true
          && (!frame || frame.step <= c.expectedFrames && c.observedFrames > 0)), '交通归档摘要或计数不匹配')
  }
  const rows = plan.actors.map((spec, i) => {
    const init = preparation?.actors[i], sample = frame?.actors[i], total = c?.actors[i]
    const decision = decisions?.[i] ?? init ?? total
    for (const a of [init, total]) {
      if (!a) continue
      requireEvidence(count(a.draw, 99) && a.draw === decision?.draw && a.selected === decision.selected
        && a.selected === (a.draw < spec.probabilityPct), '参与者抽样与计划不符')
    }
    const actorId = init?.actorId ?? total?.actorId ?? sample?.actorId
    if (actorId !== undefined) {
      requireEvidence(count(actorId) && actorId > 0 && !ids.has(actorId) && (!sample || sample.actorId === actorId)
        && (!total || total.actorId === actorId), '原生参与者编号重复或漂移')
      ids.add(actorId)
    }
    if (sample && frame) requireEvidence(decision && sample.active === (decision.selected && frame.step >= spec.triggerStep
      && frame.step < spec.triggerStep + spec.durationSteps), '实际行为与触发窗口不一致')
    if (c && total) {
      requireEvidence(total.id === spec.id && total.blueprint === spec.blueprint && total.category === spec.category
        && total.behavior === spec.behavior && total.expectedActiveSteps === (total.selected ? spec.durationSteps : 0)
        && count(total.activeSteps, Math.min(total.expectedActiveSteps, c.activeFrames))
        && (c.expectedFrames === null ? total.actorId === null : !!actorId && total.activeSteps <= Math.max(0, c.expectedFrames - spec.triggerStep + 1))
        && (!sample?.active || total.activeSteps > 0), '参与者覆盖与实际窗口不符')
    }
    return { spec, decision, sample, total, actorId }
  })
  if (cleanup) {
    const checks = cleanup.cleanupChecks
    requireEvidence(cleanup.restored === true && cleanup.brakeConfirmed === true && count(cleanup.brakeTicks, 32)
      && cleanup.brakeTicks > 0 && Array.isArray(cleanup.errors) && !cleanup.errors.length
      && Array.isArray(cleanup.destroyedActorIds) && cleanup.destroyedActorIds.length === size
      && [...ids].length === size && [...ids].every(id => cleanup.destroyedActorIds.includes(id))
      && count(cleanup.frame) && Array.isArray(checks) && checks.length >= 2 && checks.length <= 8
      && checks.every((check, i) => check?.frame === cleanup.frame - checks.length + i + 1 && Array.isArray(check.remaining)
        && (i < checks.length - 2 ? check.remaining.every(id => ids.has(id)) : !check.remaining.length))
      && (!preparation || c?.expectedFrames == null || cleanup.frame === preparation.frame + c.expectedFrames + cleanup.brakeTicks + checks.length),
    '缺少制动或连续两帧清理确认')
  }
  if (c) {
    requireEvidence((c.status === 'unverified') === (c.activeFrames === 0)
      && c.activeFrames <= c.actors.reduce((n, a) => n + a.activeSteps, 0)
      && (c.status !== 'verified' || c.observedFrames === c.expectedFrames && c.actors.every(a => a.activeSteps === a.expectedActiveSteps)),
    '覆盖结论与实测步数不一致')
  }
  return { plan, rows, preparation, frame, coverage: c, cleanup }
}
