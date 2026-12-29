<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, shallowRef, watch } from 'vue'
import DynamicsValueInput from './DynamicsValueInput.vue'
import VehicleDynamicsSelect from './VehicleDynamicsSelect.vue'
import { buildDynamicsConfig, dynamicsDraftFromProfile, dynamicsModel, emptyDynamicsDraft, fieldCapability, loadVehicleDynamicsCapabilities,
  dynamicsVectorFields, readVehicleDynamics, loadVehicleDynamics, saveVehicleDynamics, VehicleDynamicsFailure, wheelPositions,
  type DynamicsCapability, type DynamicsProfileRef, type NativeDynamicsConfig, type VehicleDynamicsCapabilities, type VehicleDynamicsProfile } from './vehicleDynamics'
import { authoringWriteState, beginAuthoringCheck, beginAuthoringWrite, finishAuthoringCheck, finishAuthoringWrite, interruptAuthoringWrite,
  operationState, sameAuthoringValue, writeBlocked, type AuthoringOperation } from './authoringWriteState'

const props = defineProps<{ blueprintId: string; modelValue?: DynamicsProfileRef; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: DynamicsProfileRef | undefined]; 'operation-state': [value: AuthoringOperation] }>()
const matrix = shallowRef<VehicleDynamicsCapabilities | null>(null), previous = shallowRef<VehicleDynamicsProfile | undefined>()
const draft = reactive(emptyDynamicsDraft(props.blueprintId)), editing = ref(false), loading = ref(false)
const error = ref(''), status = ref(''), selectorRevision = ref(0)
interface WriteTarget { name: string; config: NativeDynamicsConfig; previous?: VehicleDynamicsProfile }
const transaction = computed(() => reactive(authoringWriteState<WriteTarget>('vehicle-dynamics:' + props.blueprintId)))
const busy = computed(() => operationState(transaction.value).pending), locked = computed(() => operationState(transaction.value).unknown)
const capacityBlocked = computed(() => transaction.value.phase === 'blocked')
const unresolvedTarget = computed(() => JSON.stringify(transaction.value.target, null, 2))
const controller = new AbortController(); let revision = 0, closed = false
watch(() => operationState(transaction.value), value => emit('operation-state', value), { immediate: true, flush: 'sync' })
const groups = [
  { name: '车身与空气阻力', keys: ['massKg', 'centerOfMassM', 'dragCoefficient', 'chassisWidthM', 'chassisHeightM', 'downforceCoefficient', 'dragAreaM2', 'inertiaTensorScale', 'sleepThresholdMps', 'sleepSlopeLimit'] },
  { name: '动力总成与传动', keys: ['maxRpm', 'maxTorqueNm', 'torqueCurve', 'finalRatio', 'forwardGearRatios', 'reverseGearRatios', 'useAutomaticGears', 'gearChangeTimeS', 'revUpMoi', 'idleRpm', 'engineBrakeEffect', 'revDownRate', 'differentialType', 'frontRearSplit', 'changeUpRpm', 'changeDownRpm', 'transmissionEfficiency'] },
  { name: '转向', keys: ['steeringCurve'] },
]
const wheelFields = computed(() => matrix.value?.parameters.filter(row => row.key.startsWith('wheels.')) ?? [])
const modelSupported = computed(() => !!dynamicsModel(props.blueprintId))
const selectedCount = computed(() => Object.values(draft.enabled).filter(Boolean).length)
function fields(keys: string[]) { return matrix.value?.parameters.filter(row => keys.includes(row.key)) ?? [] }
function paths(field: DynamicsCapability) { return dynamicsVectorFields.some(key => key === field.key) ? ['x','y','z'].map(axis => `${field.key}.${axis}`) : [field.key] }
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
  if (props.disabled || writeBlocked(transaction.value) || loading.value || !modelSupported.value) return
  const current = ++revision; error.value = ''; status.value = ''; previous.value = undefined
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
  if (busy.value || loading.value || writeBlocked(transaction.value) || props.disabled) return
  error.value = ''
  let config
  try { config = buildDynamicsConfig(draft, matrix.value) } catch (cause) { error.value = cause instanceof Error ? cause.message : '参数校验失败'; return }
  const state = transaction.value, target: WriteTarget = JSON.parse(JSON.stringify({ name: draft.name.trim(), config, ...(previous.value ? { previous: previous.value } : {}) }))
  let generation:number|undefined;const blueprint = props.blueprintId
  status.value = '正在向主平台保存设计档案并独立读回…'
  try {
    generation=beginAuthoringWrite(state,target)
    const row = await saveVehicleDynamics(target.name, target.config, target.previous, controller.signal)
    if (!finishAuthoringWrite(state, generation, 'confirmed') || closed || controller.signal.aborted || props.blueprintId !== blueprint) return
    emit('update:modelValue', { resourceId: row.resourceId, resourceVersion: row.resourceVersion, resourceType: 'vehicle' })
    selectorRevision.value++; editing.value = false
    status.value = `已保存「${row.name}」第 ${row.resourceVersion} 版；仍需应用修改并保存使用它的场景或资产。未向 CARLA 写入。`
  } catch (cause) {
    const message = cause instanceof Error ? cause.message : '保存未确认', unknown = cause instanceof VehicleDynamicsFailure ? cause.outcomeUnknown : true
    if (generation!==undefined&&finishAuthoringWrite(state, generation, unknown ? 'unknown' : 'rejected', message) && !closed && props.blueprintId === blueprint) {
      error.value = message; status.value = unknown ? '结果未知，已在本会话保留提交目标；只能只读核对，关闭再开不会解除。' : '设计档案未保存，输入已保留。'
    }else if(generation===undefined&&!closed)error.value=message
  }
}
async function reconcile() {
  if (transaction.value.phase !== 'unknown') return
  const state = transaction.value, target = state.target!, generation = beginAuthoringCheck(state), blueprint = props.blueprintId
  error.value = ''
  try {
    if (!target.previous) {
      const rows = await loadVehicleDynamics(controller.signal)
      finishAuthoringCheck(state, generation, false, `只读目录已返回 ${rows.length} 项。新建写入未取得可靠资源编号，不能据相似记录或未找到判断执行结果；提交目标继续保留。`)
      return
    }
    const reference: DynamicsProfileRef = { resourceId: target.previous.resourceId, resourceVersion: target.previous.resourceVersion + 1, resourceType: 'vehicle' }
    const row = await readVehicleDynamics(reference, controller.signal)
    const matched = row.name === target.name && row.blueprintId === target.config.nativePhysics.blueprintId && sameAuthoringValue(row.config, target.config)
    if (!finishAuthoringCheck(state, generation, matched, matched ? '原提交目标的精确版本已独立读回确认' : '精确版本内容与提交目标不一致，继续保留未决写入') || closed || blueprint !== props.blueprintId) return
    emit('update:modelValue', reference); selectorRevision.value++; editing.value = false; status.value = '原写入精确版本已只读核对确认，未重发写请求。'
  } catch (cause) {
    finishAuthoringCheck(state, generation, false, (cause instanceof Error ? cause.message : '只读核对未完成') + '；未找到不表示未执行，未解除未知锁')
  }
}
watch(() => props.blueprintId, (_value, old) => { interruptAuthoringWrite(reactive(authoringWriteState('vehicle-dynamics:' + old))); revision++; editing.value = false; previous.value = undefined; error.value = ''; status.value = '' })
onBeforeUnmount(() => { closed = true; revision++; interruptAuthoringWrite(transaction.value); controller.abort() })
</script>
<template>
  <section class="dynamics-editor">
    <VehicleDynamicsSelect :key="selectorRevision" :blueprint-id="blueprintId" :model-value="modelValue" :disabled="disabled || busy || locked || capacityBlocked" @update:model-value="emit('update:modelValue', $event)"/>
    <div class="design-actions"><button type="button" :disabled="disabled || busy || locked || capacityBlocked || loading || !modelSupported" @click="begin()">新建动力学设计</button><button v-if="modelValue" type="button" :disabled="disabled || busy || locked || capacityBlocked || loading || !modelSupported" @click="begin(true)">从此档案设计新版本</button></div>
    <p v-if="capacityBlocked" role="alert" class="warning">{{ transaction.detail }}</p>
    <section v-if="locked" class="read-only"><h4>结果未知 · 未决写入保留</h4><p>重新打开设计不能解除此锁。只读核对不会重发写入；未找到记录不能证明没有执行。</p><textarea aria-label="动力学未决提交目标" readonly :value="unresolvedTarget"/><button type="button" :disabled="busy" @click="reconcile">{{ busy?'只读核对中…':'只读核对原提交目标' }}</button><p>{{ transaction.detail }}</p></section>
    <p v-if="!modelSupported" class="warning">当前蓝图尚未接入原生动力学档案。支持车型由既有平台资源契约限定为 Tesla Model 3 和 Nissan Patrol；不得套用其他车型参数。</p>
    <div v-if="editing" class="design-form"><header><h3>{{ previous ? '动力学设计 · 新版本' : '新建动力学设计' }}</h3><button type="button" :disabled="busy" @click="editing = false">收起设计</button></header>
      <div class="identity"><label>档案名称<input v-model="draft.name" :disabled="busy || locked" maxlength="256" placeholder="填写车辆及参数工况名称"/></label><label>目标 CARLA 版本<select aria-label="目标 CARLA 版本" v-model="draft.targetCarlaVersion" :disabled="busy || locked || !matrix"><option disabled value="">请选择目标版本</option><option v-for="version in matrix?.targetCarlaVersions" :key="version" :value="version">{{ version }}</option></select></label><label class="wide">参数来源<input v-model="draft.source" :disabled="busy || locked" maxlength="160" placeholder="实测档案、厂家资料或明确标识的工程设计记录"/></label></div>
      <p class="hint">蓝图 {{ blueprintId }}。仅勾选的字段写入稀疏参数；留空及未勾选项不生成默认车参数。修改目标版本会保留输入，并在保存时拦截不支持项。</p>
      <button v-if="!matrix" type="button" @click="capabilities" :disabled="loading">{{ loading ? '读取能力中…' : '重新读取能力矩阵' }}</button>
      <details v-for="group in groups" :key="group.name" open><summary>{{ group.name }}</summary><div v-for="field in fields(group.keys)" :key="field.key" class="parameter"><div class="field-title"><b>{{ field.labelZh }}</b><span>{{ field.unit }}</span></div><div v-for="path in paths(field)" :key="path" class="field"><label class="enable"><input type="checkbox" :checked="!!draft.enabled[path]" :disabled="busy || locked || !draft.targetCarlaVersion || capability(path)?.status !== 'supported' && !draft.enabled[path]" @change="toggle(path, $event)"/>{{ dynamicsVectorFields.some(key => key === field.key) ? path.slice(path.lastIndexOf('.') + 1).toUpperCase() + ' 轴写入' : '写入此参数' }}</label><DynamicsValueInput :field="field.key" :model-value="draft.values[path]" :disabled="busy || locked || !draft.enabled[path] || capability(path)?.status !== 'supported'" @update:model-value="draft.values[path] = $event"/><small :title="capability(path)?.evidence">{{ capabilityLabel(path) }}</small></div></div></details>
      <details v-for="(label,position) in wheelPositions" :key="position"><summary>{{ label }} · 轮胎、制动与驱动</summary><div v-for="field in wheelFields" :key="field.key" class="parameter"><div class="field-title"><b>{{ field.labelZh }}</b><span>{{ field.unit }}</span></div><div class="field"><label class="enable"><input type="checkbox" :checked="!!draft.enabled[`wheels.${position}.${field.key.slice(7)}`]" :disabled="busy || locked || !draft.targetCarlaVersion || capability(`wheels.${position}.${field.key.slice(7)}`)?.status !== 'supported' && !draft.enabled[`wheels.${position}.${field.key.slice(7)}`]" @change="toggle(`wheels.${position}.${field.key.slice(7)}`, $event)"/>写入此轮参数</label><DynamicsValueInput :field="field.key" :model-value="draft.values[`wheels.${position}.${field.key.slice(7)}`]" :disabled="busy || locked || !draft.enabled[`wheels.${position}.${field.key.slice(7)}`] || capability(`wheels.${position}.${field.key.slice(7)}`)?.status !== 'supported'" @update:model-value="draft.values[`wheels.${position}.${field.key.slice(7)}`] = $event"/><small :title="capability(`wheels.${position}.${field.key.slice(7)}`)?.evidence">{{ capabilityLabel(`wheels.${position}.${field.key.slice(7)}`) }}</small></div></div></details>
      <section class="read-only"><h4>轮胎、悬架与惯量边界</h4><p>轮胎宽度、侧偏刚度、弹簧刚度、悬架阻尼比：仅支持有来源的只读记录或未接入状态，不能经此设计表写入。惯量缩放为完整 X/Y/Z 正无量纲比例，不代表绝对车身惯量张量；“发动机转动惯量”也不代表车身惯量。</p></section>
      <footer><span>{{ selectedCount }} 个字段显式写入 · {{ previous ? `基于第 ${previous.resourceVersion} 版` : '创建首版' }}</span><button type="button" :disabled="busy || locked || loading || !matrix" @click="save">{{ busy ? '保存并核验中…' : '保存动力学档案并绑定' }}</button></footer>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p><p v-if="status" class="hint" role="status">{{ status }}</p>
  </section>
</template>
<style scoped>
.dynamics-editor{font-size:12px;color:#c5d9e4}.design-actions{display:flex;gap:8px;margin:12px 0;flex-wrap:wrap}button,input,select{box-sizing:border-box;min-width:0;font:inherit;border:1px solid #3a596c;border-radius:6px;background:#1a3445;color:#e5f1f6;padding:8px}button{cursor:pointer}button:disabled,input:disabled,select:disabled{opacity:.5;cursor:default}.warning,.hint{font-size:11px;line-height:1.8;color:#97b3c3}.warning{color:#e2bf87}.design-form{border:1px solid #33556c;border-radius:9px;padding:14px;background:#102737}.design-form header{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:15px}.design-form h3{font-size:14px;margin:0}.design-form header button{font-size:10px;padding:5px 9px}.identity{display:grid;grid-template-columns:1fr 1fr;gap:12px}.identity label{display:flex;flex-direction:column;gap:6px;font-size:11px}.wide{grid-column:1/-1}details{border-top:1px solid #2a4658;padding:12px 0}summary{cursor:pointer;font-size:13px;color:#d7e7f0}.parameter{padding:12px 0;border-bottom:1px dashed #2b4556}.field-title{display:flex;gap:10px;font-size:12px;align-items:center}.field-title b{font-weight:500}.field-title span{font-size:10px;color:#88a5b7}.field{display:grid;grid-template-columns:125px minmax(120px,1fr);gap:8px 15px;align-items:start;margin-top:9px}.enable{display:flex;align-items:center;gap:7px;font-size:11px}.enable input{width:14px;height:14px;accent-color:#3d9cca;padding:0}.field small{grid-column:2;font-size:10px;color:#91aabb;line-height:1.7}.read-only{padding:10px;background:#183140;border-radius:6px;font-size:11px;line-height:1.8;color:#b3c5cf}.read-only h4{margin:0;font-size:12px;font-weight:500}.read-only p{margin:6px 0 0}footer{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-top:14px;font-size:11px}.error{color:#ffbdb0;line-height:1.8;overflow-wrap:anywhere}@media(max-width:620px){.identity{grid-template-columns:1fr}.wide{grid-column:auto}.field{grid-template-columns:1fr}.field small{grid-column:1}footer{flex-wrap:wrap}}
</style>
