<script setup lang="ts">
/** 动力学配置弹层内容：在仿真工作站内完成，不跳页。
 * 只有质量档案有后端写入与 Run 应用链路（nativeMass 资源）；
 * 其余参数无后端支撑，如实标注未接入/只读核验，不造假接口。 */
import { computed, reactive, ref, watch } from 'vue'
import type { ManagedResource } from '../../../api'
import { nativeBlueprint, nativeMassSettings, readMass } from '../../resource-library/nativeMass'
import { DYNAMICS_DEFAULTS, DYNAMICS_RANGES } from '../../simulation/models/scene'

const props = defineProps<{
  resources: ManagedResource[]
  selectedId: string
  egoTypeId?: string
  native: boolean
  sceneMassKg?: number
  friction?: number
  busy?: boolean
}>()
const emit = defineEmits<{
  apply: [payload: { profileId: string; model: string; massKg: number; source: string }]
  clear: []
}>()

const groups = ['车身/载荷', '轮胎', '制动/转向', '动力', '悬架/气动', '道路/环境'] as const
const group = ref<(typeof groups)[number]>('车身/载荷')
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

/** 只读参数行：值来自已选档案/场景快照，无值时显示工程默认值并标注来源。 */
const profileValues = computed<Record<string, unknown>>(() => {
  const config = selectedAsset.value?.config ?? {}
  const profile = (config.physicsProfile ?? config.dynamics ?? {}) as Record<string, unknown>
  return profile
})
interface Row { label: string; value: string; unit: string; range: string; fallback: string; source: string; effect: string }
function row(key: keyof typeof DYNAMICS_RANGES, effect: string): Row {
  const rule = DYNAMICS_RANGES[key]
  const raw = profileValues.value[key]
  const has = typeof raw === 'number'
  return {
    label: rule.label, value: has ? String(raw) : String(DYNAMICS_DEFAULTS[key]), unit: rule.unit,
    range: `(${rule.min}, ${rule.max}]`, fallback: String(DYNAMICS_DEFAULTS[key]),
    source: has ? '用户填写' : '经验估计（工程默认值）', effect,
  }
}
const readonlyRows = computed<Record<string, Row[]>>(() => ({
  '车身/载荷': [
    row('wheelbaseM', '换资产生效 · 未接入'),
    row('lfM', '换资产生效 · 未接入'),
    row('lrM', '换资产生效 · 未接入'),
    row('cgHeightM', '只读核验 · 未接入'),
  ],
  '轮胎': [
    row('corneringStiffnessFrontNPerRad', '只读核验 · 未接入'),
    row('corneringStiffnessRearNPerRad', '只读核验 · 未接入'),
    { label: '轮胎摩擦因子', value: '未提供', unit: '无量纲', range: '—', fallback: '沿用蓝图', source: '未标注', effect: '只读核验 · 未接入' },
  ],
  '制动/转向': [
    row('maxBrakeForceN', '只读核验 · 未接入'),
    { label: '最大转向角', value: '未提供', unit: '°', range: '—', fallback: '沿用蓝图', source: '未标注', effect: '只读核验 · 未接入' },
    { label: '制动扭矩/制动力分配', value: '未提供', unit: 'N·m', range: '—', fallback: '沿用蓝图', source: '未标注', effect: '只读核验 · 未接入' },
  ],
  '动力': [
    row('maxEngineForceN', '只读核验 · 未接入'),
    row('topSpeedMps', '只读核验 · 未接入'),
    { label: '发动机扭矩曲线/变速箱齿比', value: '未提供', unit: '—', range: '—', fallback: '沿用蓝图', source: '未标注', effect: '只读核验 · 未接入' },
  ],
  '悬架/气动': [
    { label: '悬架刚度/阻尼', value: '未提供', unit: 'N/m · N·s/m', range: '—', fallback: '沿用蓝图', source: '未标注', effect: '只读核验 · 未接入' },
    { label: '风阻系数 Cd', value: '未提供', unit: '无量纲', range: '—', fallback: '沿用蓝图', source: '未标注', effect: '只读核验 · 未接入' },
  ],
  '道路/环境': [
    { label: '路面摩擦 μ', value: props.friction != null ? String(props.friction) : '未提供', unit: '无量纲',
      range: '[0.1, 0.9]', fallback: '0.8', source: props.friction != null ? '用户填写' : '未标注',
      effect: '模型层生效 · 逐轮回读未接入' },
    { label: '有效摩擦（地面 μ × 轮胎因子）', value: '未提供', unit: '无量纲', range: '—', fallback: '—',
      source: '未标注', effect: '模型层生效 · 未接入，不显示推算值' },
  ],
}))
</script>

<template>
  <section class="dynamics" aria-label="动力学参数配置" data-testid="dynamics-config">
    <nav class="groups" aria-label="动力学参数分组">
      <button v-for="name in groups" :key="name" type="button" :aria-pressed="group === name"
        @click="group = name">{{ name }}</button>
    </nav>

    <div v-if="group === '车身/载荷'" class="editor">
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
          <select v-model="draft.model" aria-label="动力学车辆模型">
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
            min="500" max="4000" step="10" />
          <input v-model.number="draft.massKg" type="number" aria-label="试验质量"
            min="0" max="10000" step="any" />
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
      <thead><tr><th>参数</th><th>当前值</th><th>单位</th><th>范围</th><th>默认值</th><th>来源</th><th>生效方式</th></tr></thead>
      <tbody>
        <tr v-for="item in readonlyRows[group]" :key="item.label">
          <td>{{ item.label }}</td><td>{{ item.value }}</td><td>{{ item.unit }}</td>
          <td>{{ item.range }}</td><td>{{ item.fallback }}</td><td>{{ item.source }}</td><td>{{ item.effect }}</td>
        </tr>
      </tbody>
    </table>
    <p class="note">未接入参数仅供核对，不会写入引擎；后端打通后在此处开放编辑，不需要跳到其他页面。</p>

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
.dynamics { display: grid; gap: 10px; }
.groups { display: flex; gap: 6px; flex-wrap: wrap; }
.groups button[aria-pressed=true] { border-color: var(--aw-color-primary); color: var(--aw-color-primary); }
.editor { display: grid; gap: 10px; }
.pair { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: 10px; }
label { display: grid; gap: 4px; min-width: 0; }
input, select, button { padding: 7px 10px; border: 1px solid var(--aw-color-border); border-radius: 5px; font: inherit;
  color: var(--aw-color-text-primary); background: var(--aw-color-panel-secondary); min-width: 0; }
button { cursor: pointer; }
button:disabled { cursor: not-allowed; opacity: .5; }
.param { border: 1px solid var(--aw-color-border); border-radius: 6px; padding: 10px 12px; background: #171a1b; }
.param-head { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: 12px; color: var(--aw-color-text-secondary); }
.param-head strong { color: var(--aw-color-text-primary); font-size: 13px; }
.tag { border: 1px solid var(--aw-color-border); border-radius: 10px; padding: 1px 8px; }
.tag.ok { color: #8fe6b6; border-color: #35d07f66; }
.reset { margin-left: auto; padding: 3px 9px; }
.param-body { display: flex; gap: 10px; align-items: center; margin-top: 8px; }
.param-body input[type=range] { flex: 1; accent-color: var(--aw-color-primary); padding: 0; }
.param-body input[type=number] { width: 120px; }
.note { margin: 0; font-size: 12px; color: var(--aw-color-text-secondary); }
p[role=alert] { margin: 0; color: var(--aw-color-warning); font-size: 12px; }
.rows { width: 100%; border-collapse: collapse; font-size: 12px; }
.rows th, .rows td { text-align: left; padding: 6px; border-bottom: 1px solid var(--aw-color-border); }
.actions { display: flex; gap: 6px; justify-content: flex-end; flex-wrap: wrap; }
.confirm { border-color: var(--aw-color-primary); color: var(--aw-color-primary); }
@media (max-width: 700px) { .rows th:nth-child(4), .rows td:nth-child(4) { display: none; } }
</style>
