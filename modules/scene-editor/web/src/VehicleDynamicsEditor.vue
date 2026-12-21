<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, shallowRef, watch } from 'vue'
import DynamicsValueInput from './DynamicsValueInput.vue'
import VehicleDynamicsSelect from './VehicleDynamicsSelect.vue'
import { buildDynamicsConfig, dynamicsDraftFromProfile, dynamicsModel, emptyDynamicsDraft, fieldCapability, loadVehicleDynamicsCapabilities,
  readVehicleDynamics, saveVehicleDynamics, VehicleDynamicsFailure, wheelPositions,
  type DynamicsCapability, type DynamicsProfileRef, type VehicleDynamicsCapabilities, type VehicleDynamicsProfile } from './vehicleDynamics'

const props = defineProps<{ blueprintId: string; modelValue?: DynamicsProfileRef; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: DynamicsProfileRef | undefined] }>()
const matrix = shallowRef<VehicleDynamicsCapabilities | null>(null), previous = shallowRef<VehicleDynamicsProfile | undefined>()
const draft = reactive(emptyDynamicsDraft(props.blueprintId)), editing = ref(false), busy = ref(false), loading = ref(false)
const error = ref(''), status = ref(''), locked = ref(false), selectorRevision = ref(0)
const controller = new AbortController(); let revision = 0
const groups = [
  { name: '车身与空气阻力', keys: ['massKg', 'centerOfMassM', 'dragCoefficient'] },
  { name: '动力总成与传动', keys: ['maxRpm', 'maxTorqueNm', 'torqueCurve', 'finalRatio', 'forwardGearRatios', 'reverseGearRatios', 'useAutomaticGears', 'gearChangeTimeS', 'revUpMoi'] },
  { name: '转向', keys: ['steeringCurve'] },
]
const wheelFields = computed(() => matrix.value?.parameters.filter(row => row.key.startsWith('wheels.')) ?? [])
const modelSupported = computed(() => !!dynamicsModel(props.blueprintId))
const selectedCount = computed(() => Object.values(draft.enabled).filter(Boolean).length)
function fields(keys: string[]) { return matrix.value?.parameters.filter(row => keys.includes(row.key)) ?? [] }
function paths(field: DynamicsCapability) { return field.key === 'centerOfMassM' ? ['x','y','z'].map(axis => `centerOfMassM.${axis}`) : [field.key] }
function capability(path: string) { return fieldCapability(matrix.value, path, draft.targetCarlaVersion) }
function capabilityLabel(path: string) { const support = capability(path); return support?.status === 'supported' ? '可配置 · 运行前仍需逐字段核验' : support?.status === 'needs-verification' ? '待真机核验 · 禁止写入' : '未接入 · 禁止写入' }
function toggle(path: string, event: Event) {
  draft.enabled[path] = (event.target as HTMLInputElement).checked
  if (draft.enabled[path] && !Object.prototype.hasOwnProperty.call(draft.values, path)) draft.values[path] = /Curve$|GearRatios$/.test(path) ? [] : null
}
async function capabilities() {
  loading.value = true; error.value = ''
  try { const value = await loadVehicleDynamicsCapabilities(controller.signal); if (!controller.signal.aborted) matrix.value = value }
  catch (cause) { if (!controller.signal.aborted) { matrix.value = null; error.value = cause instanceof Error ? cause.message : '主平台能力矩阵未读取' } }
  finally { loading.value = false }
}
async function begin(update = false) {
  if (props.disabled || busy.value || !modelSupported.value) return
  const current = ++revision; error.value = ''; status.value = ''; locked.value = false; previous.value = undefined
  Object.assign(draft, emptyDynamicsDraft(props.blueprintId)); editing.value = true
  if (!matrix.value) await capabilities()
  if (current !== revision || controller.signal.aborted) return
  if (update && props.modelValue) {
    loading.value = true
    try {
      const row = await readVehicleDynamics(props.modelValue, controller.signal)
      if (current !== revision || controller.signal.aborted) return
      if (row.blueprintId !== props.blueprintId) throw new Error('档案与当前车辆蓝图不一致')
      previous.value = row; Object.assign(draft, dynamicsDraftFromProfile(row))
    } catch (cause) { if (!controller.signal.aborted) error.value = cause instanceof Error ? cause.message : '旧档案读取失败' }
    finally { loading.value = false }
  }
}
async function save() {
  if (busy.value || loading.value || locked.value || props.disabled) return
  error.value = ''
  let config
  try { config = buildDynamicsConfig(draft, matrix.value) } catch (cause) { error.value = cause instanceof Error ? cause.message : '参数校验失败'; return }
  busy.value = true; status.value = '正在向主平台保存设计档案并独立读回…'
  try {
    const row = await saveVehicleDynamics(draft.name, config, previous.value, controller.signal)
    if (controller.signal.aborted) return
    emit('update:modelValue', { resourceId: row.resourceId, resourceVersion: row.resourceVersion, resourceType: 'vehicle' })
    selectorRevision.value++; editing.value = false
    status.value = `已保存「${row.name}」第 ${row.resourceVersion} 版；仍需保存车辆资产才能绑定。未向 CARLA 写入。`
  } catch (cause) {
    if (!controller.signal.aborted) { error.value = cause instanceof Error ? cause.message : '保存未确认'; locked.value = cause instanceof VehicleDynamicsFailure && cause.outcomeUnknown; status.value = locked.value ? '结果未知，已锁定重复提交，请先刷新档案核对主平台。' : '设计档案未保存，输入已保留。' }
  } finally { busy.value = false }
}
watch(() => props.blueprintId, () => { revision++; editing.value = false; previous.value = undefined; error.value = ''; status.value = '' })
onBeforeUnmount(() => { revision++; controller.abort() })
</script>
<template>
  <section class="dynamics-editor">
    <VehicleDynamicsSelect :key="selectorRevision" :blueprint-id="blueprintId" :model-value="modelValue" :disabled="disabled || busy" @update:model-value="emit('update:modelValue', $event)"/>
    <div class="design-actions"><button type="button" :disabled="disabled || busy || !modelSupported" @click="begin()">新建动力学设计</button><button v-if="modelValue" type="button" :disabled="disabled || busy || !modelSupported" @click="begin(true)">从此档案设计新版本</button></div>
    <p v-if="!modelSupported" class="warning">当前蓝图尚未接入原生动力学档案。支持车型由既有平台资源契约限定为 Tesla Model 3 和 Nissan Patrol；不得套用其他车型参数。</p>
    <div v-if="editing" class="design-form"><header><h3>{{ previous ? '动力学设计 · 新版本' : '新建动力学设计' }}</h3><button type="button" :disabled="busy" @click="editing = false">收起设计</button></header>
      <div class="identity"><label>档案名称<input v-model="draft.name" :disabled="busy || locked" maxlength="256" placeholder="填写车辆及参数工况名称"/></label><label>目标 CARLA 版本<select aria-label="目标 CARLA 版本" v-model="draft.targetCarlaVersion" :disabled="busy || locked || !matrix"><option disabled value="">请选择目标版本</option><option v-for="version in matrix?.targetCarlaVersions" :key="version" :value="version">{{ version }}</option></select></label><label class="wide">参数来源<input v-model="draft.source" :disabled="busy || locked" maxlength="160" placeholder="实测档案、厂家资料或明确标识的工程设计记录"/></label></div>
      <p class="hint">蓝图 {{ blueprintId }}。仅勾选的字段写入稀疏参数；留空及未勾选项不生成默认车参数。修改目标版本会保留输入，并在保存时拦截不支持项。</p>
      <button v-if="!matrix" type="button" @click="capabilities" :disabled="loading">{{ loading ? '读取能力中…' : '重新读取能力矩阵' }}</button>
      <details v-for="group in groups" :key="group.name" open><summary>{{ group.name }}</summary><div v-for="field in fields(group.keys)" :key="field.key" class="parameter"><div class="field-title"><b>{{ field.labelZh }}</b><span>{{ field.unit }}</span></div><div v-for="path in paths(field)" :key="path" class="field"><label class="enable"><input type="checkbox" :checked="!!draft.enabled[path]" :disabled="busy || locked || !draft.targetCarlaVersion || capability(path)?.status !== 'supported' && !draft.enabled[path]" @change="toggle(path, $event)"/>{{ field.key === 'centerOfMassM' ? path.slice(path.lastIndexOf('.') + 1).toUpperCase() + ' 轴写入' : '写入此参数' }}</label><DynamicsValueInput :field="field.key" :model-value="draft.values[path]" :disabled="busy || locked || !draft.enabled[path] || capability(path)?.status !== 'supported'" @update:model-value="draft.values[path] = $event"/><small :title="capability(path)?.evidence">{{ capabilityLabel(path) }}</small></div></div></details>
      <details v-for="(label,position) in wheelPositions" :key="position"><summary>{{ label }} · 轮胎、制动与驱动</summary><div v-for="field in wheelFields" :key="field.key" class="parameter"><div class="field-title"><b>{{ field.labelZh }}</b><span>{{ field.unit }}</span></div><div class="field"><label class="enable"><input type="checkbox" :checked="!!draft.enabled[`wheels.${position}.${field.key.slice(7)}`]" :disabled="busy || locked || !draft.targetCarlaVersion || capability(`wheels.${position}.${field.key.slice(7)}`)?.status !== 'supported' && !draft.enabled[`wheels.${position}.${field.key.slice(7)}`]" @change="toggle(`wheels.${position}.${field.key.slice(7)}`, $event)"/>写入此轮参数</label><DynamicsValueInput :field="field.key" :model-value="draft.values[`wheels.${position}.${field.key.slice(7)}`]" :disabled="busy || locked || !draft.enabled[`wheels.${position}.${field.key.slice(7)}`] || capability(`wheels.${position}.${field.key.slice(7)}`)?.status !== 'supported'" @update:model-value="draft.values[`wheels.${position}.${field.key.slice(7)}`] = $event"/><small :title="capability(`wheels.${position}.${field.key.slice(7)}`)?.evidence">{{ capabilityLabel(`wheels.${position}.${field.key.slice(7)}`) }}</small></div></div></details>
      <section class="read-only"><h4>轮胎、悬架与惯量边界</h4><p>轮胎宽度、侧偏刚度、弹簧刚度、悬架阻尼比：仅支持有来源的只读记录或未接入状态，不能经此设计表写入。车身惯量张量尚未接入；“发动机转动惯量”不代表车身惯量。</p></section>
      <footer><span>{{ selectedCount }} 个字段显式写入 · {{ previous ? `基于第 ${previous.resourceVersion} 版` : '创建首版' }}</span><button type="button" :disabled="busy || locked || loading || !matrix" @click="save">{{ busy ? '保存并核验中…' : '保存动力学档案并绑定' }}</button></footer>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p><p v-if="status" class="hint" role="status">{{ status }}</p>
  </section>
</template>
<style scoped>
.dynamics-editor{font-size:12px;color:#c5d9e4}.design-actions{display:flex;gap:8px;margin:12px 0;flex-wrap:wrap}button,input,select{box-sizing:border-box;min-width:0;font:inherit;border:1px solid #3a596c;border-radius:6px;background:#1a3445;color:#e5f1f6;padding:8px}button{cursor:pointer}button:disabled,input:disabled,select:disabled{opacity:.5;cursor:default}.warning,.hint{font-size:11px;line-height:1.8;color:#97b3c3}.warning{color:#e2bf87}.design-form{border:1px solid #33556c;border-radius:9px;padding:14px;background:#102737}.design-form header{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:15px}.design-form h3{font-size:14px;margin:0}.design-form header button{font-size:10px;padding:5px 9px}.identity{display:grid;grid-template-columns:1fr 1fr;gap:12px}.identity label{display:flex;flex-direction:column;gap:6px;font-size:11px}.wide{grid-column:1/-1}details{border-top:1px solid #2a4658;padding:12px 0}summary{cursor:pointer;font-size:13px;color:#d7e7f0}.parameter{padding:12px 0;border-bottom:1px dashed #2b4556}.field-title{display:flex;gap:10px;font-size:12px;align-items:center}.field-title b{font-weight:500}.field-title span{font-size:10px;color:#88a5b7}.field{display:grid;grid-template-columns:125px minmax(120px,1fr);gap:8px 15px;align-items:start;margin-top:9px}.enable{display:flex;align-items:center;gap:7px;font-size:11px}.enable input{width:14px;height:14px;accent-color:#3d9cca;padding:0}.field small{grid-column:2;font-size:10px;color:#91aabb;line-height:1.7}.read-only{padding:10px;background:#183140;border-radius:6px;font-size:11px;line-height:1.8;color:#b3c5cf}.read-only h4{margin:0;font-size:12px;font-weight:500}.read-only p{margin:6px 0 0}footer{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-top:14px;font-size:11px}.error{color:#ffbdb0;line-height:1.8;overflow-wrap:anywhere}@media(max-width:620px){.identity{grid-template-columns:1fr}.wide{grid-column:auto}.field{grid-template-columns:1fr}.field small{grid-column:1}footer{flex-wrap:wrap}}
</style>
