<script setup lang="ts">
/** 动力学配置弹层内容：在仿真工作站内完成，不跳页。
 * A 类参数（质量/轮胎/制动/转向/动力/质心等）为真配置：滑杆改动存入稀疏
 * params，保存为动力学档案新版本，Run 初始化时写入引擎并回读核对。
 * 当前值优先引擎回读真数；无回读时用档案值/工程默认值并如实标注来源。
 * 几何（轴距/轮距/尺寸）换资产生效只读；侧偏刚度/悬架为蓝图值只读回读；
 * 路面 μ 模型层未接入。只改过的参数进 params（与回读/档案基线对比），
 * 档案中本页未开放编辑的字段（扭矩曲线/齿比等）保存时原样保留。 */
import { computed, reactive, ref, watch } from 'vue'
import type { ManagedResource } from '../../resource-library/contracts/index'
import {
  DYNAMICS_CAPABILITY_MATRIX, dynamicsParamSupport, dynamicsProfileVersions, nativeBlueprint,
  nativeDynamicsSettings, readDynamics, unsupportedDynamicsParams,
  type DynamicsBinding, type DynamicsReadback, type NativeDynamicsParams, type NativeWheelParams,
  type TargetCarlaVersion, type WheelPosition,
} from '../../resource-library/nativeMass'
import DynamicsProfileSelect from '../../resource-library/views/DynamicsProfileSelect.vue'
import { DYNAMICS_DEFAULTS } from '../../simulation/models/scene'
import VehiclePreview3D, { type PreviewHighlight, type PreviewValues } from './VehiclePreview3D.vue'

const props = defineProps<{
  resources: ManagedResource[]
  selectedId: string
  /** 已冻结绑定的档案版本（历史版复现时小于当前版）。 */
  selectedVersion?: number
  egoTypeId?: string
  native: boolean
  sceneMassKg?: number
  friction?: number
  busy?: boolean
  /** 引擎回读 status.ego.geometry.dynamics；缺失时当前值退回档案值/工程默认值。 */
  readback?: DynamicsReadback | null
  /** 左右分屏时左侧车辆由外层常驻渲染，本组件只出参数列并上抛联动状态。 */
  hidePreview?: boolean
}>()
const emit = defineEmits<{
  apply: [payload: { profileId: string; profileVersion: number; model: string; massKg: number;
    params: NativeDynamicsParams; source: string; targetCarlaVersion: TargetCarlaVersion }]
  /** 选中已有档案（含历史版）即冻结绑定该版本，不升版；编辑后保存才升版。 */
  bind: [binding: DynamicsBinding]
  clear: []
  'preview-change': [state: { model: string; highlight: PreviewHighlight; label: string; values: PreviewValues }]
}>()

const groups = ['车身/载荷', '轮胎', '制动/转向', '动力', '悬架/气动', '道路/环境'] as const
/** 单页纵向排列：常用参数置顶，高级分组默认折叠，一键展开；不再有二级页签切换。 */
const advancedOpen = ref<string[]>([])
const allAdvancedOpen = computed(() => advancedOpen.value.length === groups.length)
function toggleAllAdvanced() {
  advancedOpen.value = allAdvancedOpen.value ? [] : [...groups]
}
function syncAdvanced(name: string, event: Event) {
  const open = (event.target as HTMLDetailsElement).open
  advancedOpen.value = open
    ? [...new Set([...advancedOpen.value, name])]
    : advancedOpen.value.filter(item => item !== name)
}
const models = [
  { id: 'tesla-model3', label: '纯电轿车' },
  { id: 'nissan-patrol', label: '越野型多用途车' },
]
const sourceKinds = ['用户填写', '官方规格', '经验估计'] as const
const EFFECT_RUNTIME = '运行时直接生效 · 保存档案版本后 Run 初始化写入回读'
const EFFECT_ASSET = '换资产生效 · 只读回读'
const EFFECT_BLUEPRINT = '只读回读 · 蓝图值不可运行时改'

const selectedAsset = computed(() => props.resources.find(row => row.id === props.selectedId))

interface Values {
  massKg: number; tireFriction: number; brakeFrontNm: number; brakeRearNm: number
  steerDeg: number; cgHeightM: number; tireRadiusM: number; maxTorqueNm: number
  maxRpm: number; finalRatio: number; dragCoefficient: number; handbrakeNm: number
  steeringEnabled: boolean; brakeEnabled: boolean; handbrakeEnabled: boolean
  engineEnabled: boolean; absEnabled: boolean; tractionControlEnabled: boolean
}
type ValueKey = keyof Values
const num = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : undefined
const bool = (value: unknown) => typeof value === 'boolean' ? value : undefined
const defaultCgHeight = (model: string) => model === 'nissan-patrol' ? 0.72 : DYNAMICS_DEFAULTS.cgHeightM

interface InitialState {
  profileId: string; profileVersion: number; model: string; sourceKind: string; sourceText: string
  targetCarlaVersion: TargetCarlaVersion
  values: Values; sources: Record<ValueKey, string>; archiveParams: NativeDynamicsParams
}
function initialState(asset?: ManagedResource, version?: number): InitialState {
  const versioned = asset ? dynamicsProfileVersions(asset)
    .find(row => row.version === (version ?? asset.version)) : undefined
  const profile = versioned?.profile ?? readDynamics(asset?.config)
  const archive = profile?.params ?? {}
  const model = asset && typeof asset.config.model === 'string' && nativeBlueprint(asset.config.model)
    ? asset.config.model
    : props.egoTypeId === 'vehicle.nissan.patrol' ? 'nissan-patrol' : 'tesla-model3'
  const rb = props.readback ?? undefined
  const rbWheel = (pos: WheelPosition) => rb?.wheels?.find(wheel => wheel.position === pos)
  const arcWheel = (pos: WheelPosition) => archive.wheels?.find(wheel => wheel.position === pos)
  const sources = {} as Record<ValueKey, string>
  /** 当前值优先级：引擎回读真数 > 档案值 > 工程默认值，来源如实标注。 */
  function pick<T>(key: ValueKey, readback: T | undefined, archived: T | undefined, fallback: T): T {
    if (readback !== undefined) { sources[key] = '引擎回读'; return readback }
    if (archived !== undefined) { sources[key] = '档案值'; return archived }
    sources[key] = '工程默认值（经验估计）'; return fallback
  }
  const values: Values = {
    massKg: pick('massKg', num(rb?.mass_kg), archive.massKg, props.sceneMassKg ?? DYNAMICS_DEFAULTS.massKg),
    tireFriction: pick('tireFriction', num(rbWheel('FL')?.friction_multiplier),
      arcWheel('FL')?.frictionMultiplier, 1),
    brakeFrontNm: pick('brakeFrontNm', num(rbWheel('FL')?.max_brake_torque_nm),
      arcWheel('FL')?.maxBrakeTorqueNm, 3000),
    brakeRearNm: pick('brakeRearNm', num(rbWheel('RL')?.max_brake_torque_nm),
      arcWheel('RL')?.maxBrakeTorqueNm, 2000),
    steerDeg: pick('steerDeg', num(rbWheel('FL')?.max_steer_angle_deg),
      arcWheel('FL')?.maxSteerAngleDeg, 32),
    cgHeightM: defaultCgHeight(model),
    tireRadiusM: pick('tireRadiusM', num(rbWheel('FL')?.radius_m), arcWheel('FL')?.radiusM, 0.35),
    maxTorqueNm: pick('maxTorqueNm', num(rb?.max_torque_nm), archive.maxTorqueNm, 500),
    maxRpm: pick('maxRpm', num(rb?.max_rpm), archive.maxRpm, 6000),
    finalRatio: pick('finalRatio', num(rb?.final_ratio), archive.finalRatio, 3.5),
    dragCoefficient: pick('dragCoefficient', num(rb?.drag_coefficient), archive.dragCoefficient, 0.3),
    handbrakeNm: pick('handbrakeNm', num(rbWheel('RL')?.max_handbrake_torque_nm),
      arcWheel('RL')?.maxHandbrakeTorqueNm, 3000),
    steeringEnabled: pick('steeringEnabled', bool(rbWheel('FL')?.steering_enabled), arcWheel('FL')?.steeringEnabled, true),
    brakeEnabled: pick('brakeEnabled', bool(rbWheel('FL')?.brake_enabled), arcWheel('FL')?.brakeEnabled, true),
    handbrakeEnabled: pick('handbrakeEnabled', bool(rbWheel('RL')?.handbrake_enabled), arcWheel('RL')?.handbrakeEnabled, true),
    engineEnabled: pick('engineEnabled', bool(rbWheel('FL')?.engine_enabled), arcWheel('FL')?.engineEnabled, true),
    absEnabled: pick('absEnabled', bool(rbWheel('FL')?.abs_enabled), arcWheel('FL')?.absEnabled, true),
    tractionControlEnabled: pick('tractionControlEnabled',
      bool(rbWheel('FL')?.traction_control_enabled), arcWheel('FL')?.tractionControlEnabled, true),
  }
  if (sources.massKg === '工程默认值（经验估计）' && props.sceneMassKg != null) sources.massKg = '场景快照'
  // 质心高度：centerOfMassM 为绝对值语义。保存 z = 回读 z + (目标高度 - 回读 cg 高度)。
  // 无回读（缺 z 或 cg 高度）时滑杆只预览、不发送 centerOfMassM，界面标注需回读后可配。
  const rbZ = num(rb?.center_of_mass_m?.z)
  const rbCg = num(rb?.cg_height_m)
  const arcZ = archive.centerOfMassM?.z
  if (arcZ !== undefined && rbZ !== undefined && rbCg !== undefined) {
    values.cgHeightM = rbCg + (arcZ - rbZ)
    sources.cgHeightM = '档案值'
  } else if (rbCg !== undefined) {
    values.cgHeightM = rbCg
    sources.cgHeightM = '引擎回读'
  } else if (arcZ !== undefined) {
    sources.cgHeightM = `档案值 z=${arcZ.toFixed(3)} · 需引擎回读后可配`
  } else {
    sources.cgHeightM = '工程默认值（经验估计）'
  }
  const rawSource = profile?.source ?? ''
  const kind = sourceKinds.find(k => rawSource.startsWith(k + ' · '))
  return {
    profileId: profile && asset ? asset.id : '',
    profileVersion: profile && asset ? (versioned?.version ?? asset.version) : 0,
    targetCarlaVersion: profile?.targetCarlaVersion ?? '1.0',
    model,
    sourceKind: kind ?? '用户填写',
    sourceText: kind ? rawSource.slice(kind.length + 3) : rawSource,
    values, sources, archiveParams: archive,
  }
}

const draft = reactive({ profileId: '', profileVersion: 0, model: 'tesla-model3', sourceKind: '用户填写', sourceText: '', targetCarlaVersion: '1.0' as TargetCarlaVersion })
const values = reactive<Values>(initialState(selectedAsset.value, props.selectedVersion).values)
const baseline = ref<InitialState>(initialState(selectedAsset.value, props.selectedVersion))
const sources = ref<Record<ValueKey, string>>(baseline.value.sources)
const archiveParams = ref<NativeDynamicsParams>(baseline.value.archiveParams)
function resetTo(state: InitialState) {
  Object.assign(draft, {
    profileId: state.profileId, profileVersion: state.profileVersion, model: state.model,
    sourceKind: state.sourceKind, sourceText: state.sourceText,
    targetCarlaVersion: state.targetCarlaVersion,
  })
  Object.assign(values, state.values)
  baseline.value = state
  sources.value = state.sources
  archiveParams.value = state.archiveParams
}
resetTo(initialState(selectedAsset.value, props.selectedVersion))
const dirty = computed(() => JSON.stringify({ ...draft, values })
  !== JSON.stringify({
    profileId: baseline.value.profileId, profileVersion: baseline.value.profileVersion,
    model: baseline.value.model, targetCarlaVersion: baseline.value.targetCarlaVersion,
    sourceKind: baseline.value.sourceKind, sourceText: baseline.value.sourceText,
    values: baseline.value.values,
  }))
watch(() => [props.selectedId, props.selectedVersion, props.resources], () => resetTo(initialState(selectedAsset.value, props.selectedVersion)))
/** 回读刷新时未编辑则同步新基线；编辑中不打断，基线保持打开弹层时的回读。 */
watch(() => props.readback, () => { if (!dirty.value) resetTo(initialState(selectedAsset.value, props.selectedVersion)) })
function cancel() { resetTo(baseline.value) }
function resetMass() { values.massKg = baseline.value.values.massKg }
function loadProfile(binding: DynamicsBinding | null) {
  if (!binding) { resetTo(initialState(undefined)); emit('clear'); return }
  resetTo(initialState(props.resources.find(row => row.id === binding.id), binding.version))
  emit('bind', binding)
}
const boundBinding = computed<DynamicsBinding | null>(() => draft.profileId
  ? { type: 'vehicle', id: draft.profileId, version: draft.profileVersion } : null)
const blueprint = computed(() => nativeBlueprint(draft.model))
const mismatch = computed(() => props.native && props.egoTypeId && blueprint.value !== props.egoTypeId)
const source = computed(() => draft.sourceText.trim() ? `${draft.sourceKind} · ${draft.sourceText.trim()}` : '')

const changed = (value: number, base: number) => Math.abs(value - base) > 1e-9
const round = (value: number, digits: number) => Number(value.toFixed(digits))
/** 只改过的参数进 params；未改但档案已有的项保留（此前已相对蓝图改过），
 * 本页未开放编辑的档案字段原样保留，避免保存新版本时丢失。 */
const params = computed<NativeDynamicsParams>(() => {
  const archive = archiveParams.value
  const base = baseline.value.values
  const result: NativeDynamicsParams = {}
  for (const key of ['torqueCurve', 'forwardGearRatios', 'reverseGearRatios', 'useAutomaticGears',
    'gearChangeTimeS', 'revUpMoi', 'steeringCurve'] as const) {
    if (archive[key] !== undefined) result[key] = JSON.parse(JSON.stringify(archive[key]))
  }
  const scalar = (key: 'massKg' | 'dragCoefficient' | 'maxTorqueNm' | 'maxRpm' | 'finalRatio',
    value: number, baseValue: number, digits: number) => {
    if (changed(value, baseValue)) result[key] = round(value, digits)
    else if (archive[key] !== undefined) result[key] = archive[key]
  }
  scalar('massKg', values.massKg, base.massKg, 3)
  scalar('dragCoefficient', values.dragCoefficient, base.dragCoefficient, 3)
  scalar('maxTorqueNm', values.maxTorqueNm, base.maxTorqueNm, 1)
  scalar('maxRpm', values.maxRpm, base.maxRpm, 0)
  scalar('finalRatio', values.finalRatio, base.finalRatio, 3)
  const rbZ = num(props.readback?.center_of_mass_m?.z)
  const rbCg = num(props.readback?.cg_height_m)
  if (changed(values.cgHeightM, base.cgHeightM) && rbZ !== undefined && rbCg !== undefined) {
    // 绝对值语义：z = 回读 z + (目标高度 - 回读 cg 高度)；无回读不发送 centerOfMassM。
    const z = rbZ + (values.cgHeightM - rbCg)
    const { x, y } = archive.centerOfMassM ?? {}
    result.centerOfMassM = {
      ...(x !== undefined ? { x } : {}), ...(y !== undefined ? { y } : {}), z: round(z, 3),
    }
  } else if (archive.centerOfMassM) {
    result.centerOfMassM = { ...archive.centerOfMassM }
  }
  const wheelMap = new Map<WheelPosition, NativeWheelParams>()
  const wheelFor = (pos: WheelPosition) => {
    let wheel = wheelMap.get(pos)
    if (!wheel) {
      const archived = archive.wheels?.find(item => item.position === pos)
      wheel = { position: pos }
      for (const key of ['steeringEnabled', 'brakeEnabled', 'handbrakeEnabled', 'engineEnabled'] as const) {
        if (archived?.[key] !== undefined) wheel[key] = archived[key]
      }
      wheelMap.set(pos, wheel)
    }
    return wheel
  }
  const wheelField = <K extends 'frictionMultiplier' | 'radiusM' | 'maxSteerAngleDeg'
    | 'maxBrakeTorqueNm' | 'maxHandbrakeTorqueNm' | 'steeringEnabled' | 'brakeEnabled'
    | 'handbrakeEnabled' | 'engineEnabled' | 'absEnabled' | 'tractionControlEnabled'>(
    positions: WheelPosition[], key: K, value: number | boolean, baseValue: number | boolean, digits = 3) => {
    const isChanged = typeof value === 'number' && typeof baseValue === 'number'
      ? changed(value, baseValue) : value !== baseValue
    for (const pos of positions) {
      if (isChanged) {
        wheelFor(pos)[key] = (typeof value === 'number' ? round(value, digits) : value) as never
      } else {
        const archived = archive.wheels?.find(item => item.position === pos)?.[key]
        if (archived !== undefined) wheelFor(pos)[key] = archived as never
      }
    }
  }
  const ALL: WheelPosition[] = ['FL', 'FR', 'RL', 'RR']
  wheelField(ALL, 'frictionMultiplier', values.tireFriction, base.tireFriction)
  wheelField(ALL, 'radiusM', values.tireRadiusM, base.tireRadiusM)
  wheelField(['FL', 'FR'], 'maxSteerAngleDeg', values.steerDeg, base.steerDeg, 1)
  wheelField(['FL', 'FR'], 'maxBrakeTorqueNm', values.brakeFrontNm, base.brakeFrontNm, 0)
  wheelField(['RL', 'RR'], 'maxBrakeTorqueNm', values.brakeRearNm, base.brakeRearNm, 0)
  wheelField(['RL', 'RR'], 'maxHandbrakeTorqueNm', values.handbrakeNm, base.handbrakeNm, 0)
  wheelField(['FL', 'FR'], 'steeringEnabled', values.steeringEnabled, base.steeringEnabled)
  wheelField(ALL, 'brakeEnabled', values.brakeEnabled, base.brakeEnabled)
  wheelField(['RL', 'RR'], 'handbrakeEnabled', values.handbrakeEnabled, base.handbrakeEnabled)
  wheelField(ALL, 'engineEnabled', values.engineEnabled, base.engineEnabled)
  wheelField(ALL, 'absEnabled', values.absEnabled, base.absEnabled)
  wheelField(ALL, 'tractionControlEnabled', values.tractionControlEnabled, base.tractionControlEnabled)
  const wheels = ALL.map(pos => wheelMap.get(pos))
    .filter((wheel): wheel is NativeWheelParams => !!wheel && Object.keys(wheel).length > 1)
  if (wheels.length) result.wheels = wheels
  return result
})
const paramCount = computed(() => Object.keys(params.value).length)
const massRange = computed(() => draft.model === 'nissan-patrol'
  ? { min: 1400, max: 3200, label: '越野型多用途车' }
  : { min: 1000, max: 2500, label: '纯电轿车' })
const massValid = computed(() => Number.isFinite(values.massKg)
  && values.massKg >= massRange.value.min && values.massKg <= massRange.value.max)
const unsupported = computed(() => unsupportedDynamicsParams(params.value, draft.targetCarlaVersion))
const verifyParams = computed(() => Object.entries(DYNAMICS_CAPABILITY_MATRIX)
  .filter(([, capability]) => capability.versions[draft.targetCarlaVersion].needsVerification)
  .map(([, capability]) => capability.label))
const valid = computed(() => !mismatch.value && massValid.value && paramCount.value > 0
  && !unsupported.value.length
  && !!nativeDynamicsSettings(draft.model, params.value, source.value, draft.targetCarlaVersion))
function apply() {
  if (!valid.value || props.busy) return
  emit('apply', {
    profileId: draft.profileId, profileVersion: draft.profileVersion, model: draft.model,
    massKg: values.massKg, params: params.value, source: source.value,
    targetCarlaVersion: draft.targetCarlaVersion,
  })
}

/** 3D 预览联动：选中参数行/拖动滑杆时模型对应部位高亮形变，滑杆值同步预览。 */
const selected = ref('mass')
const preview = reactive({
  wheelbase: DYNAMICS_DEFAULTS.wheelbaseM, track: 1.58, length: 4.7, width: 1.85, height: 1.45,
  corneringFront: DYNAMICS_DEFAULTS.corneringStiffnessFrontNPerRad,
  corneringRear: DYNAMICS_DEFAULTS.corneringStiffnessRearNPerRad,
  suspension: 28000, roadMu: props.friction ?? 0.8,
})
watch(() => props.friction, value => { if (value != null) preview.roadMu = value })
watch(() => draft.model, model => {
  // 车型决定几何预览基线（换资产生效，预览仅可视化）
  if (model === 'nissan-patrol') Object.assign(preview, { length: 5.17, width: 1.99, height: 1.84, wheelbase: 3.08, track: 1.70 })
  else Object.assign(preview, { length: 4.69, width: 1.85, height: 1.44, wheelbase: 2.88, track: 1.58 })
}, { immediate: true })
interface PreviewMeta { highlight: PreviewHighlight; label: () => string; strength: () => number }
const norm = (v: number, min: number, max: number) => Math.min(1, Math.max(0, (v - min) / (max - min)))
const previewMeta: Record<string, PreviewMeta> = {
  mass: { highlight: 'mass', label: () => `试验质量 ${values.massKg} kg`, strength: () => norm(values.massKg, massRange.value.min, massRange.value.max) },
  model: { highlight: 'geometry', label: () => `车型几何 ${preview.length.toFixed(2)}×${preview.width.toFixed(2)}×${preview.height.toFixed(2)} m`, strength: () => 0.6 },
  wheelbase: { highlight: 'geometry', label: () => `轴距 ${preview.wheelbase.toFixed(2)} m · 换资产生效`, strength: () => norm(preview.wheelbase, 2.4, 3.2) },
  track: { highlight: 'geometry', label: () => `轮距 ${preview.track.toFixed(2)} m · 换资产生效`, strength: () => norm(preview.track, 1.4, 1.8) },
  length: { highlight: 'geometry', label: () => `车长 ${preview.length.toFixed(2)} m · 换资产生效`, strength: () => norm(preview.length, 4, 5.6) },
  cgHeight: { highlight: 'cg', label: () => `质心高度 ${values.cgHeightM.toFixed(2)} m`, strength: () => norm(values.cgHeightM, 0.35, 0.85) },
  tireFriction: { highlight: 'tire', label: () => `轮胎摩擦系数 ${values.tireFriction.toFixed(2)}（四轮同值）`, strength: () => norm(values.tireFriction, 0.4, 1.6) },
  tireRadius: { highlight: 'tire', label: () => `轮胎半径 ${values.tireRadiusM.toFixed(3)} m（四轮同值）`, strength: () => norm(values.tireRadiusM, 0.2, 0.5) },
  corneringFront: { highlight: 'tire', label: () => `前轮胎侧偏刚度 ${Math.round(preview.corneringFront)} · 只读回读`, strength: () => norm(preview.corneringFront, 20000, 160000) },
  corneringRear: { highlight: 'tire', label: () => `后轮胎侧偏刚度 ${Math.round(preview.corneringRear)} · 只读回读`, strength: () => norm(preview.corneringRear, 20000, 160000) },
  brakeFront: { highlight: 'brake', label: () => `前轮制动扭矩 ${Math.round(values.brakeFrontNm)} N·m`, strength: () => norm(values.brakeFrontNm, 0, 8000) },
  brakeRear: { highlight: 'brake', label: () => `后轮制动扭矩 ${Math.round(values.brakeRearNm)} N·m`, strength: () => norm(values.brakeRearNm, 0, 8000) },
  handbrake: { highlight: 'brake', label: () => `手刹扭矩 ${Math.round(values.handbrakeNm)} N·m（后轮）`, strength: () => norm(values.handbrakeNm, 0, 8000) },
  steeringSwitch: { highlight: 'steer', label: () => `转向功能 ${values.steeringEnabled ? '开启' : '关闭'}（前轮）`, strength: () => values.steeringEnabled ? 0.8 : 0.2 },
  brakeSwitch: { highlight: 'brake', label: () => `行车制动 ${values.brakeEnabled ? '开启' : '关闭'}（四轮）`, strength: () => values.brakeEnabled ? 0.8 : 0.2 },
  handbrakeSwitch: { highlight: 'brake', label: () => `驻车制动 ${values.handbrakeEnabled ? '开启' : '关闭'}（后轮）`, strength: () => values.handbrakeEnabled ? 0.8 : 0.2 },
  engineSwitch: { highlight: 'power', label: () => `驱动功能 ${values.engineEnabled ? '开启' : '关闭'}（四轮）`, strength: () => values.engineEnabled ? 0.8 : 0.2 },
  abs: { highlight: 'brake', label: () => `ABS ${values.absEnabled ? '开启' : '关闭'}（四轮）`, strength: () => values.absEnabled ? 0.8 : 0.2 },
  tcs: { highlight: 'tire', label: () => `牵引力控制 TCS ${values.tractionControlEnabled ? '开启' : '关闭'}（四轮）`, strength: () => values.tractionControlEnabled ? 0.8 : 0.2 },
  steerDeg: { highlight: 'steer', label: () => `最大转向角 ${values.steerDeg.toFixed(0)}°（前轮${Math.abs(values.steerDeg) > 35 ? ' · 预览封顶 35°' : ''}）`, strength: () => norm(Math.abs(values.steerDeg), 0, 50) },
  maxTorque: { highlight: 'power', label: () => `最大扭矩 ${Math.round(values.maxTorqueNm)} N·m`, strength: () => norm(values.maxTorqueNm, 0, 1500) },
  maxRpm: { highlight: 'power', label: () => `最大转速 ${Math.round(values.maxRpm)} rpm`, strength: () => norm(values.maxRpm, 1000, 12000) },
  finalRatio: { highlight: 'power', label: () => `主减速比 ${values.finalRatio.toFixed(2)}`, strength: () => norm(values.finalRatio, 1, 8) },
  drag: { highlight: 'body', label: () => `风阻系数 ${values.dragCoefficient.toFixed(2)}`, strength: () => norm(values.dragCoefficient, 0, 1) },
  suspension: { highlight: 'suspension', label: () => `悬架刚度 ${Math.round(preview.suspension)} · 只读回读`, strength: () => norm(preview.suspension, 12000, 50000) },
  roadMu: { highlight: 'road', label: () => `路面摩擦 μ ${preview.roadMu.toFixed(2)} · 模型层未接入`, strength: () => norm(preview.roadMu, 0.1, 0.9) },
  effectiveFriction: { highlight: 'tire', label: () => `有效摩擦 μ×轮胎因子（未接入，不显示推算值）`, strength: () => 0.4 },
}
const activeMeta = computed(() => previewMeta[selected.value] ?? previewMeta.mass)
const previewValues = computed<PreviewValues>(() => ({
  massKg: values.massKg, tireFriction: values.tireFriction,
  brakeForceN: values.brakeFrontNm + values.brakeRearNm,
  steerDeg: selected.value === 'steerDeg' ? values.steerDeg : 0,
  engineForceN: values.maxTorqueNm * 16, wheelbaseM: preview.wheelbase, trackM: preview.track,
  lengthM: preview.length, widthM: preview.width, heightM: preview.height,
  cgHeightM: values.cgHeightM, roadMu: preview.roadMu,
  highlightStrength: activeMeta.value.strength(),
}))
/** 左右分屏：联动状态上抛外层左侧常驻车辆，参数调节实时高亮同一模型。 */
watch([() => draft.model, activeMeta, previewValues], () => {
  emit('preview-change', {
    model: draft.model, highlight: activeMeta.value.highlight,
    label: activeMeta.value.label(), values: previewValues.value,
  })
}, { immediate: true })

interface Row {
  label: string; value: string; unit: string; range: string; fallback: string; source: string; effect: string
  previewKey: string; changed?: boolean; disabledReason?: string
  slider?: { get: () => number; set: (v: number) => void; min: number; max: number; step: number; format: (v: number) => string; config: boolean }
  toggle?: { get: () => boolean; set: (v: boolean) => void }
}
const fixed = (digits: number) => (v: number) => v.toFixed(digits)
/** 编辑行对应的能力矩阵键（版本限制只查矩阵，不在页面另写判断）。 */
const MATRIX_KEY: Record<ValueKey, string> = {
  massKg: 'massKg', tireFriction: 'wheels.frictionMultiplier',
  brakeFrontNm: 'wheels.maxBrakeTorqueNm', brakeRearNm: 'wheels.maxBrakeTorqueNm',
  steerDeg: 'wheels.maxSteerAngleDeg', cgHeightM: 'centerOfMassM',
  tireRadiusM: 'wheels.radiusM', maxTorqueNm: 'maxTorqueNm', maxRpm: 'maxRpm',
  finalRatio: 'finalRatio', dragCoefficient: 'dragCoefficient',
  handbrakeNm: 'wheels.maxHandbrakeTorqueNm',
  steeringEnabled: 'wheels.steeringEnabled', brakeEnabled: 'wheels.brakeEnabled',
  handbrakeEnabled: 'wheels.handbrakeEnabled', engineEnabled: 'wheels.engineEnabled',
  absEnabled: 'wheels.absEnabled', tractionControlEnabled: 'wheels.tractionControlEnabled',
}
const supportOf = (key: ValueKey) => dynamicsParamSupport(MATRIX_KEY[key], draft.targetCarlaVersion)
const integer = (v: number) => String(Math.round(v))
/** 配置行：当前值=基线真数（回读/档案/默认），滑杆=保存进档案的配置值。 */
function configRow(key: ValueKey, label: string, unit: string, range: string, fallback: string,
  previewKey: string, min: number, max: number, step: number, format: (v: number) => string): Row {
  const base = baseline.value.values[key] as number
  const support = supportOf(key)
  return {
    label, value: format(base), unit, range, fallback,
    source: sources.value[key],
    effect: support.supported
      ? EFFECT_RUNTIME + (support.needsVerification ? ' · 字段语义需真机核验' : '')
      : support.note,
    disabledReason: support.supported ? undefined : support.note,
    previewKey,
    changed: changed(values[key] as number, base),
    slider: {
      get: () => values[key] as number,
      set: v => { (values as Record<string, unknown>)[key] = v },
      min, max, step, format, config: true,
    },
  }
}
function toggleRow(key: 'steeringEnabled' | 'brakeEnabled' | 'handbrakeEnabled' | 'engineEnabled'
  | 'absEnabled' | 'tractionControlEnabled', label: string, previewKey: string): Row {
  const base = baseline.value.values[key]
  const support = supportOf(key)
  return {
    label, value: base ? '开启' : '关闭', unit: '开关', range: '开/关', fallback: '开启',
    source: sources.value[key], effect: support.supported ? EFFECT_RUNTIME : support.note,
    disabledReason: support.supported ? undefined : support.note, previewKey,
    changed: values[key] !== base,
    toggle: { get: () => values[key], set: v => { values[key] = v } },
  }
}
const previewBind = (key: 'wheelbase' | 'track' | 'length' | 'roadMu', min: number, max: number,
  step: number, format: (v: number) => string): Row['slider'] => ({
  get: () => preview[key], set: v => { preview[key] = v }, min, max, step, format, config: false,
})
const rbWheel = (pos: WheelPosition) => props.readback?.wheels?.find(wheel => wheel.position === pos)
/** 只读回读行：有回读显示真数，无回读如实标注未取得，不用默认值冒充。 */
function readonlyRow(label: string, unit: string, readbackValue: number | undefined,
  format: (v: number) => string, effect: string, previewKey: string,
  slider?: Row['slider']): Row {
  return {
    label, value: readbackValue !== undefined ? format(readbackValue) : '未取得回读',
    unit, range: '—', fallback: '沿用蓝图',
    source: readbackValue !== undefined ? '引擎回读' : '未标注', effect, previewKey, slider,
  }
}
const curveSummary = computed(() => {
  const rb = props.readback
  const archive = archiveParams.value
  const torque = rb?.torque_curve?.length ?? archive.torqueCurve?.length
  const gears = rb?.forward_gear_ratios?.length ?? archive.forwardGearRatios?.length
  const steering = rb?.steering_curve?.length ?? archive.steeringCurve?.length
  if (!torque && !gears && !steering) return null
  return {
    text: [torque ? `扭矩曲线 ${torque} 点` : null, gears ? `前进档 ${gears} 档` : null,
      steering ? `转向曲线 ${steering} 点` : null].filter(Boolean).join(' · '),
    source: rb?.torque_curve?.length || rb?.forward_gear_ratios?.length ? '引擎回读' : '档案值',
  }
})
const commonRows = computed<Row[]>(() => [
  configRow('tireFriction', '轮胎摩擦系数（四轮同值）', '无量纲', '[0.4, 1.6]', '1.00', 'tireFriction', 0.4, 1.6, 0.01, fixed(2)),
  configRow('brakeFrontNm', '前轮制动扭矩', 'N·m', '[0, 8000]', '3000', 'brakeFront', 0, 8000, 50, integer),
  configRow('brakeRearNm', '后轮制动扭矩', 'N·m', '[0, 8000]', '2000', 'brakeRear', 0, 8000, 50, integer),
  configRow('steerDeg', '最大转向角（前轮）', '°', '[0, 50]', '32', 'steerDeg', 0, 50, 1, fixed(0)),
])
function cgRow(): Row {
  const row = configRow('cgHeightM', '质心高度', 'm', '[0.35, 0.85]',
    fixed(2)(defaultCgHeight(draft.model)), 'cgHeight', 0.35, 0.85, 0.01, fixed(2))
  const enabled = num(props.readback?.center_of_mass_m?.z) !== undefined
    && num(props.readback?.cg_height_m) !== undefined
  if (enabled) return { ...row, label: '质心高度（换算 centerOfMassM.z 绝对值）' }
  return {
    ...row, label: '质心高度（需引擎回读后可配）', changed: false,
    effect: '需引擎回读后可配 · 当前仅预览，不保存',
    slider: row.slider ? { ...row.slider, config: false } : row.slider,
  }
}
const advancedSections = computed<{ name: string; rows: Row[] }[]>(() => [
  {
    name: '车身/载荷',
    rows: [
      cgRow(),
      readonlyRow('轴距', 'm', undefined, fixed(2), EFFECT_ASSET, 'wheelbase',
        previewBind('wheelbase', 2.4, 3.2, 0.01, fixed(2))),
      readonlyRow('轮距', 'm', undefined, fixed(2), EFFECT_ASSET, 'track',
        previewBind('track', 1.4, 1.8, 0.01, fixed(2))),
      readonlyRow('车长 × 车宽 × 车高', 'm', undefined, fixed(2), EFFECT_ASSET, 'length',
        previewBind('length', 4.0, 5.6, 0.01, fixed(2))),
    ],
  },
  {
    name: '轮胎',
    rows: [
      configRow('tireRadiusM', '轮胎半径（四轮同值）', 'm', '[0.2, 0.5]', '0.350', 'tireRadius', 0.2, 0.5, 0.005, fixed(3)),
      readonlyRow('前轮胎侧偏刚度', 'N/rad', num(rbWheel('FL')?.cornering_stiffness), integer, EFFECT_BLUEPRINT, 'corneringFront'),
      readonlyRow('后轮胎侧偏刚度', 'N/rad', num(rbWheel('RL')?.cornering_stiffness), integer, EFFECT_BLUEPRINT, 'corneringRear'),
      readonlyRow('轮胎宽度', 'm', num(rbWheel('FL')?.wheel_width_m), fixed(3), EFFECT_BLUEPRINT, 'tireRadius'),
    ],
  },
  {
    name: '制动/转向',
    rows: [
      configRow('handbrakeNm', '手刹扭矩（后轮）', 'N·m', '[0, 8000]', '3000', 'handbrake', 0, 8000, 50, integer),
      toggleRow('steeringEnabled', '转向功能开关（前轮）', 'steeringSwitch'),
      toggleRow('brakeEnabled', '行车制动开关（四轮）', 'brakeSwitch'),
      toggleRow('handbrakeEnabled', '驻车制动开关（后轮）', 'handbrakeSwitch'),
      toggleRow('absEnabled', 'ABS 防抱死（四轮）', 'abs'),
      toggleRow('tractionControlEnabled', '牵引力控制 TCS（四轮）', 'tcs'),
    ],
  },
  {
    name: '动力',
    rows: [
      configRow('maxTorqueNm', '最大扭矩', 'N·m', '[0, 1500]', '500', 'maxTorque', 0, 1500, 10, integer),
      configRow('maxRpm', '最大转速', 'rpm', '[1000, 12000]', '6000', 'maxRpm', 1000, 12000, 100, integer),
      configRow('finalRatio', '主减速比', '无量纲', '[1, 8]', '3.50', 'finalRatio', 1, 8, 0.05, fixed(2)),
      toggleRow('engineEnabled', '驱动功能开关（四轮）', 'engineSwitch'),
      {
        label: '扭矩曲线 / 变速箱齿比 / 转向曲线',
        value: curveSummary.value?.text ?? '未取得回读', unit: '—', range: '—', fallback: '沿用蓝图',
        source: curveSummary.value?.source ?? '未标注',
        effect: '运行时直接生效 · 本页未开放编辑，档案已有值保存时保留', previewKey: 'maxTorque',
      },
    ],
  },
  {
    name: '悬架/气动',
    rows: [
      readonlyRow('悬架刚度（前轮）', 'N/m', num(rbWheel('FL')?.spring_rate), integer, EFFECT_BLUEPRINT, 'suspension'),
      readonlyRow('悬架阻尼比（前轮）', '无量纲', num(rbWheel('FL')?.suspension_damping_ratio), fixed(2), EFFECT_BLUEPRINT, 'suspension'),
      configRow('dragCoefficient', '风阻系数', '无量纲', '[0, 1]', '0.30', 'drag', 0, 1, 0.01, fixed(2)),
    ],
  },
  {
    name: '道路/环境',
    rows: [
      {
        label: '路面摩擦 μ', value: props.friction != null ? String(props.friction) : '未提供',
        unit: '无量纲', range: '[0.1, 0.9]', fallback: '0.8',
        source: props.friction != null ? '用户填写' : '未标注',
        effect: '模型层未接入 · 逐轮回读未接入', previewKey: 'roadMu',
        slider: previewBind('roadMu', 0.1, 0.9, 0.01, fixed(2)),
      },
      {
        label: '有效摩擦（地面 μ × 轮胎因子）', value: '未提供', unit: '无量纲', range: '—', fallback: '—',
        source: '未标注', effect: '模型层未接入，不显示推算值', previewKey: 'effectiveFriction',
      },
    ],
  },
])
</script>

<template>
  <section class="dynamics" aria-label="动力学参数配置" data-testid="dynamics-config">
    <div class="layout" :class="{ single: hidePreview }">
      <div v-if="!hidePreview" class="preview-col">
        <VehiclePreview3D :model="draft.model" :highlight="activeMeta.highlight"
          :label="activeMeta.label()" :values="previewValues" />
        <p class="note">点击/聚焦右侧任一参数或拖动滑杆，模型对应部位实时高亮/形变；动力参数聚焦时前引擎盖自动打开展示动力舱，切走自动合上；配置滑杆保存进动力学档案，只读行滑杆只改预览。</p>
      </div>
      <div class="editor-col">

    <h3 class="section-title">常用参数 <small>试验质量 · 轮胎摩擦 · 前/后制动扭矩 · 最大转向角，全部在本页直接调</small></h3>
    <div class="editor">
      <div class="pair">
        <DynamicsProfileSelect :resources="resources" :model-value="boundBinding"
          label="动力学档案" allow-new :required="false" :disabled="busy"
          @update:model-value="loadProfile" />
        <label>车辆模型（决定几何，换资产生效）
          <select v-model="draft.model" aria-label="动力学车辆模型" @focus="selected = 'model'">
            <option v-for="item in models" :key="item.id" :value="item.id">{{ item.label }}</option>
          </select>
        </label>
        <label>目标 CARLA 版本（档案保存后冻结）
          <select v-model="draft.targetCarlaVersion" aria-label="目标 CARLA 版本">
            <option value="1.0">CARLA 1.0</option>
            <option value="0.9.16">CARLA 0.9.16</option>
          </select>
        </label>
      </div>
      <p class="note">选中已有档案（含历史版）即按该版本冻结绑定，不升版；改动参数后保存生成新版本并改绑新版。
        <template v-if="verifyParams.length">目标版本中{{ verifyParams.join('、') }}的字段语义需真机核验，未核验前不宣称已验证。</template></p>
      <div class="param">
        <div class="param-head">
          <strong>试验质量</strong>
          <span>kg · 范围 {{ massRange.min }}–{{ massRange.max }} · 当前 {{ baseline.values.massKg }}（{{ sources.massKg }}）</span>
          <span class="tag">来源：{{ draft.sourceKind }}</span>
          <span class="tag ok">{{ EFFECT_RUNTIME }}</span>
          <button type="button" class="reset" @click="resetMass">重置</button>
        </div>
        <div class="param-body">
          <input v-model.number="values.massKg" type="range" aria-label="试验质量滑杆"
            :min="massRange.min" :max="massRange.max" step="10" @focus="selected = 'mass'" @input="selected = 'mass'" />
          <input v-model.number="values.massKg" type="number" aria-label="试验质量"
            :min="massRange.min" :max="massRange.max" step="any" @focus="selected = 'mass'" />
          <span>kg</span>
        </div>
        <p class="note">当前值优先引擎回读真数；改过的参数保存为动力学档案新版本并绑定当前任务草稿，Run 初始化时写入引擎并回读核对，停止时恢复原值。未改参数不进档案（沿用蓝图/回读基线）。</p>
      </div>
      <div class="pair">
        <label>参数来源
          <select v-model="draft.sourceKind" aria-label="参数来源">
            <option v-for="kind in sourceKinds" :key="kind" :value="kind">{{ kind }}</option>
          </select>
        </label>
        <label>来源说明（必填）
          <input v-model="draft.sourceText" aria-label="来源说明" placeholder="实测记录编号或试验工况依据" />
        </label>
      </div>
      <p v-if="!massValid" role="alert">试验质量超出{{ massRange.label }}合理区间 {{ massRange.min }}–{{ massRange.max }} kg，请调整后再应用。</p>
      <p v-else-if="mismatch" role="alert">所选模型蓝图 {{ blueprint }} 与原生场景自车 {{ egoTypeId }} 不一致，禁止应用。</p>
      <p v-else-if="!source" role="alert">请填写来源说明后再应用（来源为必填）。</p>
      <p v-else-if="unsupported.length" role="alert">保存前拦截：以下参数不支持 CARLA {{ draft.targetCarlaVersion }}，不能保存到该版本档案——{{ unsupported.map(row => row.label + '（' + row.note + '）').join('；') }}。请改选目标版本或换一份档案。</p>
      <p v-else-if="!paramCount" role="alert">尚未调整任何参数：拖动滑杆改动后保存为动力学档案，只保存改过的参数。</p>
      <p v-else-if="!valid" role="alert">参数超出允许范围，请核对后再应用。</p>
      <p v-else-if="draft.profileId && !dirty" class="note">已按所选版本 v{{ draft.profileVersion }} 冻结绑定；未改动时不升版，改动参数后保存生成新版本。</p>
      <p v-else class="note">本次将保存 {{ paramCount }} 项参数进动力学档案（稀疏 params，只含改动项与档案已有项），目标 CARLA {{ draft.targetCarlaVersion }}。</p>
    </div>

    <table class="rows">
      <thead><tr><th>参数</th><th>当前值</th><th>配置值（保存进档案）</th><th>来源</th><th>生效方式</th></tr></thead>
      <tbody>
        <tr v-for="item in commonRows" :key="item.label"
          :class="{ active: selected === item.previewKey }" tabindex="0"
          @click="selected = item.previewKey" @focus="selected = item.previewKey">
          <td>{{ item.label }}<small>{{ item.unit }} · 范围 {{ item.range }} · 默认 {{ item.fallback }}</small><small v-if="item.disabledReason" class="disabled-reason">{{ item.disabledReason }}</small></td>
          <td>{{ item.value }}</td>
          <td class="slider-cell">
            <template v-if="item.slider">
              <input type="range" :aria-label="item.label + (item.slider.config ? '配置滑杆' : '预览滑杆')"
                :min="item.slider.min" :max="item.slider.max" :step="item.slider.step"
                :disabled="!!item.disabledReason" :title="item.disabledReason"
                :value="item.slider.get()"
                @focus="selected = item.previewKey"
                @input="selected = item.previewKey; item.slider.set(Number(($event.target as HTMLInputElement).value))" />
              <span class="slider-value">{{ item.slider.format(item.slider.get()) }}<em v-if="item.changed">已改</em></span>
            </template>
            <label v-else-if="item.toggle" class="toggle">
              <input type="checkbox" :aria-label="item.label" :checked="item.toggle.get()"
                :disabled="!!item.disabledReason" :title="item.disabledReason"
                @focus="selected = item.previewKey"
                @change="selected = item.previewKey; item.toggle.set(($event.target as HTMLInputElement).checked)" />
              <span>{{ item.toggle.get() ? '开启' : '关闭' }}<em v-if="item.changed">已改</em></span>
            </label>
            <span v-else>—</span>
          </td>
          <td>{{ item.source }}</td><td>{{ item.effect }}</td>
        </tr>
      </tbody>
    </table>
    <div class="advanced-head">
      <h3 class="section-title">高级参数 <small>质心 · 轮胎半径 · 动力 · 手刹/ABS/TCS · 几何与蓝图只读项，默认收起</small></h3>
      <button type="button" class="toggle-all" @click="toggleAllAdvanced">
        {{ allAdvancedOpen ? '收起全部高级参数' : '一键展开全部高级参数' }}
      </button>
    </div>
    <details v-for="section in advancedSections" :key="section.name" class="group-section"
      :open="advancedOpen.includes(section.name)" @toggle="syncAdvanced(section.name, $event)">
      <summary>{{ section.name }}<small>{{ section.rows.length }} 项 · 点击展开/收起，参数仍在本页</small></summary>
    <table class="rows">
      <thead><tr><th>参数</th><th>当前值</th><th>配置值（保存进档案）</th><th>来源</th><th>生效方式</th></tr></thead>
      <tbody>
        <tr v-for="item in section.rows" :key="item.label"
          :class="{ active: selected === item.previewKey }" tabindex="0"
          @click="selected = item.previewKey" @focus="selected = item.previewKey">
          <td>{{ item.label }}<small>{{ item.unit }} · 范围 {{ item.range }} · 默认 {{ item.fallback }}</small><small v-if="item.disabledReason" class="disabled-reason">{{ item.disabledReason }}</small></td>
          <td>{{ item.value }}</td>
          <td class="slider-cell">
            <template v-if="item.slider">
              <input type="range" :aria-label="item.label + (item.slider.config ? '配置滑杆' : '预览滑杆')"
                :min="item.slider.min" :max="item.slider.max" :step="item.slider.step"
                :disabled="!!item.disabledReason" :title="item.disabledReason"
                :value="item.slider.get()"
                @focus="selected = item.previewKey"
                @input="selected = item.previewKey; item.slider.set(Number(($event.target as HTMLInputElement).value))" />
              <span class="slider-value">{{ item.slider.format(item.slider.get()) }}<em v-if="item.changed">已改</em></span>
            </template>
            <label v-else-if="item.toggle" class="toggle">
              <input type="checkbox" :aria-label="item.label" :checked="item.toggle.get()"
                :disabled="!!item.disabledReason" :title="item.disabledReason"
                @focus="selected = item.previewKey"
                @change="selected = item.previewKey; item.toggle.set(($event.target as HTMLInputElement).checked)" />
              <span>{{ item.toggle.get() ? '开启' : '关闭' }}<em v-if="item.changed">已改</em></span>
            </label>
            <span v-else>—</span>
          </td>
          <td>{{ item.source }}</td><td>{{ item.effect }}</td>
        </tr>
      </tbody>
    </table>
    </details>
    <p class="note">几何参数换资产生效、侧偏刚度与悬架为蓝图值只读回读、路面 μ 模型层未接入，均不在此写入；其余配置保存进动力学档案，后端打通曲线/齿比编辑后仍在此处开放，不需要跳到其他页面。</p>
      </div>
    </div>

    <div class="actions">
      <span class="note">正式任务必须绑定动力学档案，不能沿用未绑定状态保存任务。</span>
      <button type="button" :disabled="busy || !dirty" @click="cancel">取消修改</button>
      <button type="button" class="confirm" :disabled="busy || !valid || (!!draft.profileId && !dirty)" @click="apply">
        {{ draft.profileId ? '应用并保存新版本' : '应用并新建档案' }}
      </button>
    </div>
  </section>
</template>

<style scoped>
.dynamics { display: grid; gap: 10px; font-variant-numeric: tabular-nums; }
.layout { display: grid; grid-template-columns: minmax(420px, 6fr) minmax(0, 7fr); gap: 12px;
  height: clamp(500px, 60vh, 660px); align-items: stretch; }
.layout.single { grid-template-columns: minmax(0, 1fr); height: auto; }
.layout.single .editor-col { overflow: visible; padding-right: 0; }
.preview-col { display: flex; flex-direction: column; gap: 8px; min-height: 0; }
.preview-col :deep(.preview3d) { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.preview-col :deep(.stage) { flex: 1; height: auto; min-height: 0; }
.editor-col { display: grid; gap: 10px; min-width: 0; min-height: 0; overflow-y: auto;
  align-content: start; padding-right: 6px; scrollbar-width: thin; }
.section-title { margin: 0; font-size: 13px; letter-spacing: .04em; color: var(--aw-color-text-primary); }
.section-title small { color: var(--bench-muted); font-weight: 400; margin-left: 6px; }
.advanced-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.toggle-all { padding: 4px 10px; font-size: 12px; }
.group-section { border: 1px solid var(--bench-line); border-radius: 4px; background: #12171a; }
.group-section summary { cursor: pointer; padding: 8px 11px; font-size: 12.5px; font-weight: 700;
  color: var(--aw-color-text-primary); list-style-position: inside; }
.group-section summary small { color: var(--bench-muted); font-weight: 400; margin-left: 8px; }
.group-section .rows { width: calc(100% - 14px); margin: 0 7px 7px; }
@media (max-width: 980px) { .layout { grid-template-columns: 1fr; height: auto; }
  .preview-col :deep(.stage) { height: 360px; flex: none; }
  .editor-col { overflow: visible; } }
.editor { display: grid; gap: 10px; }
.pair { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: 10px; }
label { display: grid; gap: 4px; min-width: 0; font-size: 12px; color: var(--aw-color-text-secondary); }
input, select, button { padding: 7px 10px; border: 1px solid var(--bench-edge); border-radius: 4px; font: inherit;
  color: var(--aw-color-text-primary); background: var(--bench-inset); min-width: 0; }
button { cursor: pointer; transition: border-color .12s, color .12s; }
button:disabled { cursor: not-allowed; opacity: .5; }
.param { border: 1px solid var(--bench-line); border-left: 2px solid var(--aw-color-primary);
  border-radius: 4px; padding: 10px 12px; background: #14181a; }
.param-head { display: flex; gap: 7px; align-items: center; flex-wrap: wrap; font-size: 11.5px; color: var(--bench-muted); }
.param-head strong { color: var(--aw-color-text-primary); font-size: 13px; letter-spacing: .03em; }
.tag { border: 1px solid var(--bench-edge); border-radius: 3px; padding: 1px 7px; font-size: 11px; }
.tag.ok { color: #8fe6b6; border-color: rgb(53 208 127 / 45%); background: var(--bench-accent-dim); }
.reset { margin-left: auto; padding: 3px 9px; font-size: 12px; }
.param-body { display: flex; gap: 12px; align-items: center; margin-top: 9px; }
.param-body input[type=range] { flex: 1; accent-color: var(--aw-color-primary); padding: 0; }
.param-body input[type=number] { width: 124px; font-family: var(--bench-mono); }
.note { margin: 0; font-size: 11.5px; color: var(--bench-muted); line-height: 1.6; }
p[role=alert] { margin: 0; color: var(--aw-color-warning); font-size: 12px; }
.rows { width: 100%; border-collapse: collapse; font-size: 12px; }
.rows th { font-size: 11px; letter-spacing: .06em; color: var(--bench-muted); }
.rows th, .rows td { text-align: left; padding: 6px 7px; border-bottom: 1px solid var(--bench-line); }
.rows tbody tr { cursor: pointer; }
.rows tbody tr:hover { background: #1a2022; }
.rows tbody tr.active { background: rgb(53 208 127 / 10%); box-shadow: inset 2px 0 0 var(--aw-color-primary); }
.rows td small { display: block; color: var(--bench-muted); font-size: 11px; margin-top: 2px; }
.slider-cell { min-width: 150px; }
.slider-cell input[type=range] { width: 104px; accent-color: var(--aw-color-primary); padding: 0; vertical-align: middle; }
.slider-value { font-family: var(--bench-mono); margin-left: 7px; color: #8fe6b6; }
.slider-value em, .toggle em { font-style: normal; margin-left: 5px; font-size: 10.5px; color: var(--aw-color-warning); }
.toggle { display: inline-flex; gap: 7px; align-items: center; cursor: pointer; }
.toggle input { accent-color: var(--aw-color-primary); }
.actions { display: flex; gap: 6px; justify-content: flex-end; flex-wrap: wrap; }
.confirm { border-color: rgb(53 208 127 / 60%); color: #8fe6b6; }
.disabled-reason { color: var(--aw-color-warning) !important; }
input:disabled { opacity: .45; cursor: not-allowed; }
@media (max-width: 700px) { .rows th:nth-child(4), .rows td:nth-child(4) { display: none; } }
</style>
