/** Supported by the dedicated Run traffic path. Never substitute an available blueprint for another category. */
export const trafficModels = {
  sedan: { name: '轿车', blueprint: 'vehicle.tesla.model3' },
  suv: { name: 'SUV', blueprint: 'vehicle.nissan.patrol' },
  truck: { name: '货车', blueprint: 'vehicle.carlacola.actors' },
  bus: { name: '公交车', blueprint: 'vehicle.fuso.mitsubishi' },
  bicycle: { name: '自行车', blueprint: 'vehicle.bh.crossbike' },
  pedestrian: { name: '行人', blueprint: 'walker.pedestrian.0015' },
} as const
export const trafficBehaviors = { cruise: '巡航', 'lead-brake': '前车制动', 'wrong-way': '逆行', cross: '横穿' } as const
export type TrafficCategory = keyof typeof trafficModels
export type TrafficBehavior = keyof typeof trafficBehaviors
export interface TrafficActor {
  id: string
  category: TrafficCategory
  blueprint: string
  behavior: TrafficBehavior
  distanceM: number
  speedMps: number
  triggerStep: number
  durationSteps: number
  probabilityPct: number
}
export interface TrafficPlan {
  schemaVersion: 'aw-hil.run-traffic/1'
  seed: number
  actors: TrafficActor[]
}
export interface TrafficDraw {
  id: string; behavior: TrafficBehavior; triggerStep: number; durationSteps: number; probabilityPct: number
  draw: number; selected: boolean
}
interface TrafficIdentity {
  id: string; actorId: number; blueprint: string; category: TrafficCategory; behavior: TrafficBehavior
  x: number; y: number; z: number; yawDeg: number; speedMps: number; control: Record<string, unknown>
}
export interface TrafficPreparation {
  frame: number
  preparationTicks: number
  actors: (TrafficIdentity & { draw: number; selected: boolean })[]
}
export interface TrafficFrame {
  frame: number
  step: number
  actors: (TrafficIdentity & { active: boolean })[]
}
export interface TrafficCleanup {
  frame: number; restored: boolean; destroyedActorIds: number[]; brakeConfirmed: boolean
  brakeTicks: number; cleanupChecks: {frame: number; remaining: number[]}[]; errors: string[]
}
export interface TrafficCoverage {
  status: 'verified' | 'partial' | 'unverified'
  plan: TrafficPlan; planSha256: string; evidenceSha256: string | null
  expectedFrames: number | null; observedFrames: number; actorCount: number; selectedCount: number
  activeFrames: number; restored: boolean; productionAccepted: false
  actors: { id: string; actorId: number | null; blueprint: string; category: TrafficCategory; behavior: TrafficBehavior
    draw: number; selected: boolean; activeSteps: number; expectedActiveSteps: number }[]
}

export const trafficTemplates = {
  following: '跟车制动', crossing: '行人横穿', reverse: '逆行', mixed: '混合交通',
}
export type TrafficTemplate = keyof typeof trafficTemplates
export function trafficActor(index: number, category: TrafficCategory, behavior: TrafficBehavior, distanceM: number,
                             speedMps = 3, triggerStep = 1, durationSteps = 20): TrafficActor {
  return { id: 'npc-' + (index + 1), category, blueprint: trafficModels[category].blueprint, behavior,
    distanceM, speedMps, triggerStep, durationSteps, probabilityPct: 100 }
}
export function trafficTemplate(key: TrafficTemplate): TrafficPlan {
  const templates = {
    following: [trafficActor(0, 'sedan', 'lead-brake', 15, 3, 10, 8)],
    crossing: [trafficActor(0, 'pedestrian', 'cross', 15, 1.4, 3, 18)],
    reverse: [trafficActor(0, 'suv', 'wrong-way', 28, 3, 3, 18)],
    mixed: [trafficActor(0, 'sedan', 'lead-brake', 15, 3, 10, 8),
      trafficActor(1, 'pedestrian', 'cross', 31, 1.4, 3, 18),
      trafficActor(2, 'bicycle', 'cruise', 47, 2), trafficActor(3, 'suv', 'cruise', 63, 4)],
  }
  return { schemaVersion: 'aw-hil.run-traffic/1', seed: 42, actors: templates[key] }
}
export function speedLimit(category: TrafficCategory) {
  return category === 'pedestrian' ? 2.5 : category === 'bicycle' ? 5 : 8
}
const validKey = (values: object, input: unknown) => typeof input === 'string' && Object.prototype.hasOwnProperty.call(values, input)
const inRange = (v: number, min: number, max: number) => Number.isFinite(v) && v >= min && v <= max
const integer = (v: number, min: number, max: number) => Number.isInteger(v) && inRange(v, min, max)

export function readTrafficPlan(value: unknown): TrafficPlan {
  const plan = value as TrafficPlan
  if (plan?.schemaVersion !== 'aw-hil.run-traffic/1' || Object.keys(plan).length !== 3
      || !Array.isArray(plan.actors) || !integer(plan.actors.length, 1, 4)) {
    throw new Error('同场交通计划版本或数量无效，须配置 1–4 个参与者')
  }
  if (!integer(plan.seed, 0, 4294967295)) throw new Error('交通随机种子须为 0–4294967295 的整数')
  for (let i = 0; i < plan.actors.length; i++) {
    const a = plan.actors[i]
    const id = 'npc-' + (i + 1)
    if (a?.id !== id || Object.keys(a).length !== 9 || !validKey(trafficModels, a.category)
      || a.blueprint !== trafficModels[a.category].blueprint || !validKey(trafficBehaviors, a.behavior)
      || (a.category === 'pedestrian') !== (a.behavior === 'cross')) {
      throw new Error(id + ' 的身份、类型、原生蓝图或行为不受支持')
    }
    if (!inRange(a.distanceM, 8, 100) || (i && a.distanceM - plan.actors[i - 1].distanceM < 12)) {
      throw new Error(id + ' 初始距离应为 8–100 m，依次至少间隔 12 m')
    }
    if (!inRange(a.speedMps, .5, speedLimit(a.category))) {
      throw new Error(id + ' 目标速度应为 0.5–' + speedLimit(a.category) + ' m/s')
    }
    if (!integer(a.triggerStep, 1, 1200) || !integer(a.durationSteps, 1, 1200) || !integer(a.probabilityPct, 0, 100)) {
      throw new Error(id + ' 的起始步和持续步数须为 1–1200 的整数，触发概率须为 0–100 的整数')
    }
    if (a.behavior === 'cruise' && (a.triggerStep !== 1 || a.probabilityPct !== 100)) {
      throw new Error(id + ' 巡航必须从第 1 步开始，触发概率为 100%')
    }
  }
  return plan
}

export function checkTrafficDraws(plan: TrafficPlan, input: unknown): TrafficDraw[] {
  if (!Array.isArray(input) || input.length !== plan.actors.length || !plan.actors.every((actor, i) => {
    const row = input[i]
    return row?.id === actor.id && row.behavior === actor.behavior && row.triggerStep === actor.triggerStep
      && row.durationSteps === actor.durationSteps && row.probabilityPct === actor.probabilityPct
      && integer(row.draw, 0, 99) && row.selected === (row.draw < actor.probabilityPct)
  })) throw new Error('同场交通抽样结果与任务计划不一致')
  return input
}

export function trafficSummary(plan: TrafficPlan) {
  return plan.actors.length + ' 个参与者 · 种子 ' + plan.seed + ' · ' + plan.actors.map(a =>
    trafficModels[a.category].name + ' ' + trafficBehaviors[a.behavior]).join('、')
}

export function sameTraffic(a?: TrafficPlan, b?: TrafficPlan) {
  if (!a || !b) return a === b
  return a.schemaVersion === b.schemaVersion && a.seed === b.seed && a.actors.length === b.actors.length
    && a.actors.every((item, i) => Object.entries(item).every(([key, value]) => b.actors[i][key as keyof TrafficActor] === value))
}
