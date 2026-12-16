<script setup lang="ts">
/** 动力学配置弹层内容：在仿真工作站内完成，不跳页。
 * 只有质量档案有后端写入与 Run 应用链路（nativeMass 资源）；
 * 其余参数无后端支撑，如实标注未接入/只读核验，不造假接口。 */
import { computed, reactive, ref, watch } from 'vue'
import type { ManagedResource } from '../../../api'
import { nativeBlueprint, nativeMassSettings, readMass } from '../../resource-library/nativeMass'
import { DYNAMICS_DEFAULTS, DYNAMICS_RANGES } from '../../simulation/models/scene'
import VehiclePreview3D, { type PreviewHighlight, type PreviewValues } from './VehiclePreview3D.vue'

const props = defineProps<{
  resources: ManagedResource[]
  selectedId: string
  egoTypeId?: string
  native: boolean
  sceneMassKg?: number
  friction?: number
  busy?: boolean
  /** 左右分屏时左侧车辆由外层常驻渲染，本组件只出参数列并上抛联动状态。 */
  hidePreview?: boolean
}>()
const emit = defineEmits<{
  apply: [payload: { profileId: string; model: string; massKg: number; source: string }]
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
  { id: 'tesla-model3', label: 'Tesla Model 3（轿车）' },
  { id: 'nissan-patrol', label: 'Nissan Patrol（SUV）' },
]
const sourceKinds = ['用户填写', '官方规格', '经验估计'] as const

const massProfiles = computed(() => props.resources.filter(row => row.type === 'vehicle' && readMass(row.config)))
const selectedAsset = computed(() => props.resources.find(row => row.id === props.selectedId))

interface Draft { profileId: string; model: string; massKg: number; sourceKind: string; sourceText: string }
function initialDraft(): Draft {
  const asset = selectedAsset.value
  const mass = readMass(asset?.config)
  const model = asset && typeof asset.config.model === 'string' && nativeBlueprint(asset.config.model)
    ? asset.config.model
    : props.egoTypeId === 'vehicle.nissan.patrol' ? 'nissan-patrol' : 'tesla-model3'
  const rawSource = mass?.source ?? ''
  const kind = sourceKinds.find(k => rawSource.startsWith(k + ' · '))
  return {
    profileId: mass && asset ? asset.id : '',
    model,
    massKg: mass?.massKg ?? props.sceneMassKg ?? DYNAMICS_DEFAULTS.massKg,
    sourceKind: kind ?? '用户填写',
    sourceText: kind ? rawSource.slice(kind.length + 3) : rawSource,
  }
}
const draft = reactive<Draft>(initialDraft())
const baseline = ref<Draft>(initialDraft())
watch(() => [props.selectedId, props.resources], () => {
  Object.assign(draft, initialDraft())
  baseline.value = initialDraft()
})
const dirty = computed(() => JSON.stringify(draft) !== JSON.stringify(baseline.value))
function cancel() { Object.assign(draft, baseline.value) }
function resetMass() { draft.massKg = props.sceneMassKg ?? DYNAMICS_DEFAULTS.massKg }
function loadProfile(id: string) {
  draft.profileId = id
  const asset = props.resources.find(row => row.id === id)
  const mass = readMass(asset?.config)
  if (!asset || !mass) return
  draft.model = String(asset.config.model)
  draft.massKg = mass.massKg
  const kind = sourceKinds.find(k => mass.source.startsWith(k + ' · '))
  draft.sourceKind = kind ?? '用户填写'
  draft.sourceText = kind ? mass.source.slice(kind.length + 3) : mass.source
}
const blueprint = computed(() => nativeBlueprint(draft.model))
const mismatch = computed(() => props.native && props.egoTypeId && blueprint.value !== props.egoTypeId)
const source = computed(() => draft.sourceText.trim() ? `${draft.sourceKind} · ${draft.sourceText.trim()}` : '')
const valid = computed(() => !mismatch.value && !!nativeMassSettings(draft.model, draft.massKg, source.value))
function apply() {
  if (!valid.value || props.busy) return
  emit('apply', { profileId: draft.profileId, model: draft.model, massKg: draft.massKg, source: source.value })
}

/** 3D 预览联动：选中参数行/拖动滑杆时模型对应部位高亮形变。
 * 未接入参数的滑杆只改预览值，不保存、不写入引擎，界面如实标注。 */
const selected = ref('mass')
const preview = reactive({
  tireFriction: 1, brakeForce: DYNAMICS_DEFAULTS.maxBrakeForceN, steerDeg: 32,
  engineForce: DYNAMICS_DEFAULTS.maxEngineForceN, topSpeed: DYNAMICS_DEFAULTS.topSpeedMps,
  wheelbase: DYNAMICS_DEFAULTS.wheelbaseM, track: 1.58, length: 4.7, width: 1.85, height: 1.45,
  cgHeight: DYNAMICS_DEFAULTS.cgHeightM, suspension: 28000, cd: 0.23,
  corneringFront: DYNAMICS_DEFAULTS.corneringStiffnessFrontNPerRad,
  corneringRear: DYNAMICS_DEFAULTS.corneringStiffnessRearNPerRad,
  roadMu: props.friction ?? 0.8,
})
watch(() => props.friction, value => { if (value != null) preview.roadMu = value })
watch(() => draft.model, model => {
  // 车型决定几何预览基线（换资产生效，预览仅可视化）
  if (model === 'nissan-patrol') Object.assign(preview, { length: 5.17, width: 1.99, height: 1.84, wheelbase: 3.08, track: 1.70, cgHeight: 0.72 })
  else Object.assign(preview, { length: 4.69, width: 1.85, height: 1.44, wheelbase: 2.88, track: 1.58, cgHeight: 0.55 })
})
interface PreviewMeta { highlight: PreviewHighlight; label: () => string; strength: () => number }
const norm = (v: number, min: number, max: number) => Math.min(1, Math.max(0, (v - min) / (max - min)))
const previewMeta: Record<string, PreviewMeta> = {
  mass: { highlight: 'mass', label: () => `试验质量 ${draft.massKg} kg`, strength: () => norm(draft.massKg, 500, 4000) },
  model: { highlight: 'geometry', label: () => `车型几何 ${preview.length.toFixed(2)}×${preview.width.toFixed(2)}×${preview.height.toFixed(2)} m`, strength: () => 0.6 },
  wheelbase: { highlight: 'geometry', label: () => `轴距 ${preview.wheelbase.toFixed(2)} m · 换资产生效`, strength: () => norm(preview.wheelbase, 2.2, 3.6) },
  lf: { highlight: 'geometry', label: () => `前轴距 ${DYNAMICS_DEFAULTS.lfM} m · 换资产生效`, strength: () => 0.5 },
  lr: { highlight: 'geometry', label: () => `后轴距 ${DYNAMICS_DEFAULTS.lrM} m · 换资产生效`, strength: () => 0.5 },
  track: { highlight: 'geometry', label: () => `轮距 ${preview.track.toFixed(2)} m · 换资产生效`, strength: () => norm(preview.track, 1.3, 1.9) },
  length: { highlight: 'geometry', label: () => `车长 ${preview.length.toFixed(2)} m · 换资产生效`, strength: () => norm(preview.length, 4, 5.6) },
  width: { highlight: 'geometry', label: () => `车宽 ${preview.width.toFixed(2)} m · 换资产生效`, strength: () => norm(preview.width, 1.6, 2.2) },
  height: { highlight: 'geometry', label: () => `车高 ${preview.height.toFixed(2)} m · 换资产生效`, strength: () => norm(preview.height, 1.3, 2) },
  cgHeight: { highlight: 'cg', label: () => `质心高度 ${preview.cgHeight.toFixed(2)} m`, strength: () => norm(preview.cgHeight, 0.3, 1) },
  tireFriction: { highlight: 'tire', label: () => `轮胎摩擦系数 ${preview.tireFriction.toFixed(2)}`, strength: () => norm(preview.tireFriction, 0.4, 1.6) },
  corneringFront: { highlight: 'tire', label: () => `前轮胎侧偏刚度 ${Math.round(preview.corneringFront)} N/rad`, strength: () => norm(preview.corneringFront, 20000, 160000) },
  corneringRear: { highlight: 'tire', label: () => `后轮胎侧偏刚度 ${Math.round(preview.corneringRear)} N/rad`, strength: () => norm(preview.corneringRear, 20000, 160000) },
  brakeForce: { highlight: 'brake', label: () => `最大制动力 ${Math.round(preview.brakeForce)} N`, strength: () => norm(preview.brakeForce, 4000, 24000) },
  steerDeg: { highlight: 'steer', label: () => `最大转向角 ${preview.steerDeg.toFixed(0)}°`, strength: () => norm(Math.abs(preview.steerDeg), 0, 40) },
  engineForce: { highlight: 'power', label: () => `最大驱动力 ${Math.round(preview.engineForce)} N`, strength: () => norm(preview.engineForce, 3000, 16000) },
  topSpeed: { highlight: 'power', label: () => `最高车速 ${(preview.topSpeed * 3.6).toFixed(0)} km/h`, strength: () => norm(preview.topSpeed, 10, 60) },
  suspension: { highlight: 'suspension', label: () => `悬架刚度 ${Math.round(preview.suspension)} N/m`, strength: () => norm(preview.suspension, 12000, 50000) },
  cd: { highlight: 'body', label: () => `风阻系数 Cd ${preview.cd.toFixed(2)}`, strength: () => norm(preview.cd, 0.15, 0.45) },
  roadMu: { highlight: 'road', label: () => `路面摩擦 μ ${preview.roadMu.toFixed(2)}`, strength: () => norm(preview.roadMu, 0.1, 0.9) },
  effectiveFriction: { highlight: 'tire', label: () => `有效摩擦 μ×轮胎因子（未接入，不显示推算值）`, strength: () => 0.4 },
}
const activeMeta = computed(() => previewMeta[selected.value] ?? previewMeta.mass)
const previewValues = computed<PreviewValues>(() => ({
  massKg: draft.massKg, tireFriction: preview.tireFriction, brakeForceN: preview.brakeForce,
  steerDeg: selected.value === 'steerDeg' ? preview.steerDeg : 0,
  engineForceN: preview.engineForce, wheelbaseM: preview.wheelbase, trackM: preview.track,
  lengthM: preview.length, widthM: preview.width, heightM: preview.height,
  cgHeightM: preview.cgHeight, roadMu: preview.roadMu,
  highlightStrength: activeMeta.value.strength(),
}))
/** 左右分屏：联动状态上抛外层左侧常驻车辆，参数调节实时高亮同一模型。 */
watch([() => draft.model, activeMeta, previewValues], () => {
  emit('preview-change', {
    model: draft.model, highlight: activeMeta.value.highlight,
    label: activeMeta.value.label(), values: previewValues.value,
  })
}, { immediate: true })

/** 只读参数行：值来自已选档案/场景快照，无值时显示工程默认值并标注来源。 */
const profileValues = computed<Record<string, unknown>>(() => {
  const config = selectedAsset.value?.config ?? {}
  const profile = (config.physicsProfile ?? config.dynamics ?? {}) as Record<string, unknown>
  return profile
})
interface Row {
  label: string; value: string; unit: string; range: string; fallback: string; source: string; effect: string
  previewKey: string
  slider?: { get: () => number; set: (v: number) => void; min: number; max: number; step: number; format: (v: number) => string }
}
function row(key: keyof typeof DYNAMICS_RANGES, effect: string, previewKey: string,
  slider?: Row['slider']): Row {
  const rule = DYNAMICS_RANGES[key]
  const raw = profileValues.value[key]
  const has = typeof raw === 'number'
  return {
    label: rule.label, value: has ? String(raw) : String(DYNAMICS_DEFAULTS[key]), unit: rule.unit,
    range: `(${rule.min}, ${rule.max}]`, fallback: String(DYNAMICS_DEFAULTS[key]),
    source: has ? '用户填写' : '经验估计（工程默认值）', effect, previewKey, slider,
  }
}
const bind = (key: keyof typeof preview, min: number, max: number, step: number,
  format: (v: number) => string): Row['slider'] => ({
  get: () => preview[key], set: v => { preview[key] = v }, min, max, step, format,
})
const fixed = (digits: number) => (v: number) => v.toFixed(digits)
const readonlyRows = computed<Record<string, Row[]>>(() => ({
  '车身/载荷': [
    row('wheelbaseM', '换资产生效 · 未接入', 'wheelbase', bind('wheelbase', 2.2, 3.6, 0.01, fixed(2))),
    { label: '轮距', value: '未提供', unit: 'm', range: '—', fallback: '沿用蓝图', source: '未标注', effect: '换资产生效 · 未接入',
      previewKey: 'track', slider: bind('track', 1.3, 1.9, 0.01, fixed(2)) },
    { label: '车长 × 车宽 × 车高', value: '未提供', unit: 'm', range: '—', fallback: '沿用蓝图', source: '未标注', effect: '换资产生效 · 未接入',
      previewKey: 'length', slider: bind('length', 4.0, 5.6, 0.01, fixed(2)) },
    row('lfM', '换资产生效 · 未接入', 'lf'),
    row('lrM', '换资产生效 · 未接入', 'lr'),
    row('cgHeightM', '只读核验 · 未接入', 'cgHeight', bind('cgHeight', 0.3, 1.0, 0.01, fixed(2))),
  ],
  '轮胎': [
    { label: '轮胎摩擦系数', value: '未提供', unit: '无量纲', range: '[0.4, 1.6]', fallback: '沿用蓝图', source: '经验估计（工程默认值）', effect: '只读核验 · 未接入',
      previewKey: 'tireFriction', slider: bind('tireFriction', 0.4, 1.6, 0.01, fixed(2)) },
    row('corneringStiffnessFrontNPerRad', '只读核验 · 未接入', 'corneringFront', bind('corneringFront', 20000, 160000, 1000, v => String(Math.round(v)))),
    row('corneringStiffnessRearNPerRad', '只读核验 · 未接入', 'corneringRear', bind('corneringRear', 20000, 160000, 1000, v => String(Math.round(v)))),
  ],
  '制动/转向': [
    row('maxBrakeForceN', '只读核验 · 未接入', 'brakeForce', bind('brakeForce', 4000, 24000, 100, v => String(Math.round(v)))),
    { label: '最大转向角', value: '未提供', unit: '°', range: '[-40, 40]', fallback: '沿用蓝图', source: '经验估计（工程默认值）', effect: '只读核验 · 未接入',
      previewKey: 'steerDeg', slider: bind('steerDeg', -40, 40, 1, fixed(0)) },
    { label: '制动扭矩/制动力分配', value: '未提供', unit: 'N·m', range: '—', fallback: '沿用蓝图', source: '未标注', effect: '只读核验 · 未接入', previewKey: 'brakeForce' },
  ],
  '动力': [
    row('maxEngineForceN', '只读核验 · 未接入', 'engineForce', bind('engineForce', 3000, 16000, 100, v => String(Math.round(v)))),
    row('topSpeedMps', '只读核验 · 未接入', 'topSpeed', bind('topSpeed', 10, 60, 0.5, fixed(1))),
    { label: '发动机扭矩曲线/变速箱齿比', value: '未提供', unit: '—', range: '—', fallback: '沿用蓝图', source: '未标注', effect: '只读核验 · 未接入', previewKey: 'engineForce' },
  ],
  '悬架/气动': [
    { label: '悬架刚度/阻尼', value: '未提供', unit: 'N/m · N·s/m', range: '—', fallback: '沿用蓝图', source: '经验估计（工程默认值）', effect: '只读核验 · 未接入',
      previewKey: 'suspension', slider: bind('suspension', 12000, 50000, 500, v => String(Math.round(v))) },
    { label: '风阻系数 Cd', value: '未提供', unit: '无量纲', range: '[0.15, 0.45]', fallback: '沿用蓝图', source: '经验估计（工程默认值）', effect: '只读核验 · 未接入',
      previewKey: 'cd', slider: bind('cd', 0.15, 0.45, 0.01, fixed(2)) },
  ],
  '道路/环境': [
    { label: '路面摩擦 μ', value: props.friction != null ? String(props.friction) : '未提供', unit: '无量纲',
      range: '[0.1, 0.9]', fallback: '0.8', source: props.friction != null ? '用户填写' : '未标注',
      effect: '模型层生效 · 逐轮回读未接入', previewKey: 'roadMu', slider: bind('roadMu', 0.1, 0.9, 0.01, fixed(2)) },
    { label: '有效摩擦（地面 μ × 轮胎因子）', value: '未提供', unit: '无量纲', range: '—', fallback: '—',
      source: '未标注', effect: '模型层生效 · 未接入，不显示推算值', previewKey: 'effectiveFriction' },
  ],
}))
/** 常用参数置顶：轮胎摩擦、路面 μ、制动、转向（试验质量在上方编辑区）。 */
const commonKeys = ['tireFriction', 'roadMu', 'brakeForce', 'steerDeg']
const commonRows = computed<Row[]>(() => commonKeys
  .map(key => Object.values(readonlyRows.value).flat().find(item => item.previewKey === key))
  .filter((item): item is Row => !!item))
const commonLabels = new Set(commonRows.value.map(item => item.label))
const advancedSections = computed(() => groups.map(name => ({
  name,
  rows: readonlyRows.value[name].filter(item => !commonLabels.has(item.label)),
})).filter(section => section.rows.length))
</script>

<template>
  <section class="dynamics" aria-label="动力学参数配置" data-testid="dynamics-config">
    <div class="layout" :class="{ single: hidePreview }">
      <div v-if="!hidePreview" class="preview-col">
        <VehiclePreview3D :model="draft.model" :highlight="activeMeta.highlight"
          :label="activeMeta.label()" :values="previewValues" />
        <p class="note">点击/聚焦右侧任一参数或拖动滑杆，模型对应部位实时高亮/形变；未接入参数的滑杆只改预览，不保存、不写入引擎。</p>
      </div>
      <div class="editor-col">

    <h3 class="section-title">常用参数 <small>试验质量 · 轮胎摩擦 · 路面 μ · 制动 · 转向，全部在本页直接调</small></h3>
    <div class="editor">
      <div class="pair">
        <label>质量档案
          <select :value="draft.profileId" aria-label="质量档案" @change="loadProfile(($event.target as HTMLSelectElement).value)">
            <option value="">新建档案（应用时保存为新版本）</option>
            <option v-for="item in massProfiles" :key="item.id" :value="item.id">
              {{ item.name }} · v{{ item.version }} · {{ readMass(item.config)?.massKg }} kg
            </option>
          </select>
        </label>
        <label>车辆模型（决定几何，换资产生效）
          <select v-model="draft.model" aria-label="动力学车辆模型" @focus="selected = 'model'">
            <option v-for="item in models" :key="item.id" :value="item.id">{{ item.label }}</option>
          </select>
        </label>
      </div>
      <div class="param">
        <div class="param-head">
          <strong>试验质量</strong>
          <span>kg · 范围 (0, 10000] · 默认 {{ sceneMassKg ?? DYNAMICS_DEFAULTS.massKg }}（{{ sceneMassKg ? '引擎回读' : '工程默认值' }}）</span>
          <span class="tag">来源：{{ draft.sourceKind }}</span>
          <span class="tag ok">运行时直接生效</span>
          <button type="button" class="reset" @click="resetMass">重置</button>
        </div>
        <div class="param-body">
          <input v-model.number="draft.massKg" type="range" aria-label="试验质量滑杆"
            min="500" max="4000" step="10" @focus="selected = 'mass'" @input="selected = 'mass'" />
          <input v-model.number="draft.massKg" type="number" aria-label="试验质量"
            min="0" max="10000" step="any" @focus="selected = 'mass'" />
          <span>kg</span>
        </div>
        <p class="note">质量在单车 Run 初始化时写入引擎并回读核对，停止时恢复原值；应用后保存为车辆资源新版本并绑定当前任务草稿。</p>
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
      <p v-if="mismatch" role="alert">所选模型蓝图 {{ blueprint }} 与原生场景自车 {{ egoTypeId }} 不一致，禁止应用。</p>
      <p v-else-if="!valid" role="alert">请填写 (0, 10000] kg 质量和来源说明后再应用。</p>
    </div>

    <table class="rows">
      <thead><tr><th>参数</th><th>当前值</th><th>预览调节（不保存）</th><th>来源</th><th>生效方式</th></tr></thead>
      <tbody>
        <tr v-for="item in commonRows" :key="item.label"
          :class="{ active: selected === item.previewKey }" tabindex="0"
          @click="selected = item.previewKey" @focus="selected = item.previewKey">
          <td>{{ item.label }}<small>{{ item.unit }} · 范围 {{ item.range }} · 默认 {{ item.fallback }}</small></td>
          <td>{{ item.value }}</td>
          <td class="slider-cell">
            <template v-if="item.slider">
              <input type="range" :aria-label="item.label + '预览滑杆'"
                :min="item.slider.min" :max="item.slider.max" :step="item.slider.step"
                :value="item.slider.get()"
                @focus="selected = item.previewKey"
                @input="selected = item.previewKey; item.slider.set(Number(($event.target as HTMLInputElement).value))" />
              <span class="slider-value">{{ item.slider.format(item.slider.get()) }}</span>
            </template>
            <span v-else>—</span>
          </td>
          <td>{{ item.source }}</td><td>{{ item.effect }}</td>
        </tr>
      </tbody>
    </table>
    <div class="advanced-head">
      <h3 class="section-title">高级参数 <small>几何 · 侧偏刚度 · 动力 · 悬架气动等，默认收起</small></h3>
      <button type="button" class="toggle-all" @click="toggleAllAdvanced">
        {{ allAdvancedOpen ? '收起全部高级参数' : '一键展开全部高级参数' }}
      </button>
    </div>
    <details v-for="section in advancedSections" :key="section.name" class="group-section"
      :open="advancedOpen.includes(section.name)" @toggle="syncAdvanced(section.name, $event)">
      <summary>{{ section.name }}<small>{{ section.rows.length }} 项 · 点击展开/收起，参数仍在本页</small></summary>
    <table class="rows">
      <thead><tr><th>参数</th><th>当前值</th><th>预览调节（不保存）</th><th>来源</th><th>生效方式</th></tr></thead>
      <tbody>
        <tr v-for="item in section.rows" :key="item.label"
          :class="{ active: selected === item.previewKey }" tabindex="0"
          @click="selected = item.previewKey" @focus="selected = item.previewKey">
          <td>{{ item.label }}<small>{{ item.unit }} · 范围 {{ item.range }} · 默认 {{ item.fallback }}</small></td>
          <td>{{ item.value }}</td>
          <td class="slider-cell">
            <template v-if="item.slider">
              <input type="range" :aria-label="item.label + '预览滑杆'"
                :min="item.slider.min" :max="item.slider.max" :step="item.slider.step"
                :value="item.slider.get()"
                @focus="selected = item.previewKey"
                @input="selected = item.previewKey; item.slider.set(Number(($event.target as HTMLInputElement).value))" />
              <span class="slider-value">{{ item.slider.format(item.slider.get()) }}</span>
            </template>
            <span v-else>—</span>
          </td>
          <td>{{ item.source }}</td><td>{{ item.effect }}</td>
        </tr>
      </tbody>
    </table>
    </details>
    <p class="note">未接入参数仅供核对与 3D 预览，不会写入引擎；后端打通后在此处开放正式编辑，不需要跳到其他页面。</p>
      </div>
    </div>

    <div class="actions">
      <button type="button" :disabled="busy || !selectedId" @click="emit('clear')">沿用场景快照</button>
      <button type="button" :disabled="busy || !dirty" @click="cancel">取消修改</button>
      <button type="button" class="confirm" :disabled="busy || !valid" @click="apply">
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
.actions { display: flex; gap: 6px; justify-content: flex-end; flex-wrap: wrap; }
.confirm { border-color: rgb(53 208 127 / 60%); color: #8fe6b6; }
@media (max-width: 700px) { .rows th:nth-child(4), .rows td:nth-child(4) { display: none; } }
</style>
