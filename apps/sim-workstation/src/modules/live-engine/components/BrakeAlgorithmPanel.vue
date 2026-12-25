<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { api } from '../api/index'
import { ApiResponseError } from '../../../shared/http/index'
import { type Algorithm } from '../../algorithms/contracts/index'
import { AwButton, AwInput, AwPanel, AwSelect } from '../../../shared/components'
import { BRAKING_LIMITS, BRAKE_WASM_MAX_BYTES, brakingAlgorithmInput, defaultBraking, makeWasmBrakePlugin,
  parsePidBaselineParameters, PID_RUNTIME, verifyWasmBrakePlugin, type WasmBrakePlugin } from '../models/pidBraking'
import { makeBrakeTrialInput, runBrakeWasm } from '../services/brakeWasm'

const props = withDefaults(defineProps<{ sourceKey?: string; ownership?: boolean }>(), { sourceKey: '', ownership: false })
const emit = defineEmits<{ (event: 'saved', algorithm: Algorithm): void; (event: 'select', reference: string): void }>()
const algorithms = shallowRef<Algorithm[]>([]), selectedId = ref<string | number | null>('__new__')
// The loaded draft owns its edit baseline. Refreshing the list cannot advance
// that baseline or turn an existing draft into a create request.
const editBaseline = shallowRef<{ id: string; version: number } | null>(null)
const name = ref('CARLA 提前制动PID基准（非被测AI）')
const transport = ref<string | number | null>('builtin'), endpoint = ref('http://127.0.0.1:9000/brake')
const form = reactive<Record<string, string | number | boolean>>({ targetSpeedKmh: 5, lookaheadM: 4, maxSteps: 40, ...defaultBraking() })
const busy = ref(false), error = ref(''), message = ref(''), uncertain = ref(false)
const saving = ref(false)
const loadInvalid = ref(false)
const saved = shallowRef<Algorithm | null>(null)
const wasm = shallowRef<WasmBrakePlugin | null>(null), wasmName = ref(''), fileBusy = ref(false), fileError = ref('')
const trialInput = ref(JSON.stringify(makeBrakeTrialInput(), null, 2)), trialBusy = ref(false), trialError = ref('')
const trialResult = shallowRef<{ output: Record<string, unknown>; elapsedMs: number } | null>(null)
let disposed = false, generation = 0, controller: AbortController | null = null, writeInFlight = false
let fileGeneration = 0, trialGeneration = 0, trialController: AbortController | null = null, fileController: AbortController | null = null
const options = computed(() => [{ value: '__new__', label: '新建制动配置算法' },
  ...algorithms.value.map(value => ({ value: value.id, label: `${value.name} · v${value.version}` }))])
const fields = [
  { key: 'targetSpeedKmh', label: '目标速度 (km/h)', min: 0, max: 10, step: .5 },
  { key: 'lookaheadM', label: '前视距离 (m)', min: 1, max: 15, step: .5 },
  { key: 'maxSteps', label: '每Run最大步数', min: 1, max: 60, step: 1 },
  { key: 'minimumDistanceM', label: '提前制动最小距离 (m)', min: BRAKING_LIMITS.minimumDistanceM[0], max: BRAKING_LIMITS.minimumDistanceM[1], step: .5 },
  { key: 'reactionTimeSec', label: '反应时间 (s)', min: BRAKING_LIMITS.reactionTimeSec[0], max: BRAKING_LIMITS.reactionTimeSec[1], step: .1 },
  { key: 'comfortableDecelMps2', label: '舒适减速度 (m/s²)', min: BRAKING_LIMITS.comfortableDecelMps2[0], max: BRAKING_LIMITS.comfortableDecelMps2[1], step: .1 },
  { key: 'lateralMarginM', label: '提前制动横向范围 (m)', min: BRAKING_LIMITS.lateralMarginM[0], max: BRAKING_LIMITS.lateralMarginM[1], step: .1 },
  { key: 'brakeStrength', label: '提前制动力度 (0–1)', min: BRAKING_LIMITS.brakeStrength[0], max: BRAKING_LIMITS.brakeStrength[1], step: .1 },
]
const number = (value: string | number | boolean | undefined) => typeof value === 'string' && !value.trim() ? NaN : typeof value === 'boolean' ? NaN : Number(value)
const input = computed(() => {
  try {
    if (transport.value === 'wasm' && (!wasm.value || fileBusy.value || fileError.value)) throw new Error('请先选择并核验当前WASM文件；未使用旧文件保存。')
    return { value: brakingAlgorithmInput(name.value, { runtime: PID_RUNTIME, targetSpeedKmh: number(form.targetSpeedKmh),
      lookaheadM: number(form.lookaheadM), maxSteps: number(form.maxSteps), braking: { enabled: form.enabled === true,
        minimumDistanceM: number(form.minimumDistanceM), reactionTimeSec: number(form.reactionTimeSec),
        comfortableDecelMps2: number(form.comfortableDecelMps2), lateralMarginM: number(form.lateralMarginM), brakeStrength: number(form.brakeStrength) },
      ...(transport.value === 'rest' ? { brakePlugin: { contractVersion: 'aw-hil.braking/1.0' as const, transport: 'rest' as const, endpoint: endpoint.value } }
        : transport.value === 'wasm' ? { brakePlugin: wasm.value! } : {}) }), error: '' }
  } catch (cause) { return { value: null, error: cause instanceof Error ? cause.message : String(cause) } }
})
const blocked = computed(() => busy.value || props.ownership || uncertain.value || loadInvalid.value || fileBusy.value)
const canTrial = computed(() => transport.value === 'wasm' && !!wasm.value && !fileBusy.value && !fileError.value && !trialBusy.value)
function resetTrial() { trialGeneration++; trialController?.abort(); trialController = null; trialBusy.value = false; trialError.value = ''; trialResult.value = null }
function resetFile() { fileGeneration++; fileController?.abort(); fileController = null; wasm.value = null; wasmName.value = ''; fileError.value = ''; fileBusy.value = false; resetTrial() }
function current(signal: AbortSignal, version: number) { return !disposed && !signal.aborted && generation === version }
function choose(value: string | number | null) {
  if (busy.value || props.ownership) return
  selectedId.value = value
  editBaseline.value = null
  resetFile()
  saved.value = null; message.value = ''; error.value = ''; loadInvalid.value = false
  if (value === '__new__') {
    name.value = 'CARLA 提前制动PID基准（非被测AI）'
    Object.assign(form, { targetSpeedKmh: 5, lookaheadM: 4, maxSteps: 40, ...defaultBraking() })
    transport.value = 'builtin'
    return
  }
  const valueRecord = algorithms.value.find(item => item.id === value)
  if (!valueRecord) { error.value = '未找到所选算法，请刷新列表。'; loadInvalid.value = true; return }
  if ((valueRecord.params?.brakePlugin as Record<string, unknown> | undefined)?.transport === 'wasm') {
    transport.value = 'wasm'; void loadSelectedWasm(valueRecord); return
  }
  try {
    const parameters = parsePidBaselineParameters(valueRecord.params)
    if (!Number.isInteger(valueRecord.version) || valueRecord.version < 1) throw new Error('所选算法缺少有效编辑版本，请刷新列表。')
    editBaseline.value = { id: valueRecord.id, version: valueRecord.version }
    name.value = valueRecord.name
    Object.assign(form, parameters, parameters.braking ?? defaultBraking())
    transport.value = parameters.brakePlugin?.transport ?? 'builtin'
    endpoint.value = parameters.brakePlugin?.transport === 'rest' ? parameters.brakePlugin.endpoint : 'http://127.0.0.1:9000/brake'
    message.value = parameters.braking ? '已载入此版本；保存参数变更将形成新版本。' : '旧PID版本保持原强制停车机制；保存后增加独立提前制动配置。'
    uncertain.value = false
  } catch (cause) { error.value = cause instanceof Error ? cause.message : String(cause); loadInvalid.value = true }
}
async function loadSelectedWasm(index: Algorithm) {
  const version = ++fileGeneration, owned = new AbortController()
  let parametersLoaded = false
  fileController = owned
  fileBusy.value = true; fileError.value = ''; wasm.value = null
  try {
    const record = await api.getAlgorithm(index.id, owned.signal)
    if (disposed || fileGeneration !== version || owned.signal.aborted) return
    if (record.id !== index.id || !Number.isInteger(record.version) || record.version < index.version || record.type !== 'control' || record.protocol !== 'none') throw new Error('完整算法版本与所选索引不符，请刷新列表。')
    const parameters = parsePidBaselineParameters(record.params)
    if (parameters.brakePlugin?.transport !== 'wasm') throw new Error('所选算法当前版本已改变插件类型，请刷新后重新选择。')
    name.value = record.name
    Object.assign(form, parameters, parameters.braking ?? defaultBraking())
    editBaseline.value = { id: record.id, version: record.version }
    algorithms.value = algorithms.value.map(item => item.id === record.id ? record : item)
    parametersLoaded = true
    const value = await verifyWasmBrakePlugin(parameters.brakePlugin)
    if (!disposed && fileGeneration === version && !owned.signal.aborted) {
      wasm.value = value; wasmName.value = '已保存版本内嵌WASM文件'
      message.value = `已读取并核验完整算法 ${record.id}@v${record.version}；保存参数变更将形成新版本。`
      loadInvalid.value = false; uncertain.value = false
    }
  } catch (cause) {
    if (!disposed && fileGeneration === version && !owned.signal.aborted) { fileError.value = cause instanceof Error ? cause.message : String(cause); loadInvalid.value = !parametersLoaded }
  } finally { if (fileController === owned) fileController = null; if (!disposed && fileGeneration === version) fileBusy.value = false }
}
function readFile(file: File): Promise<ArrayBuffer> {
  if (typeof file.arrayBuffer === 'function') return file.arrayBuffer()
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => reader.result instanceof ArrayBuffer ? resolve(reader.result) : reject(new Error('WASM文件读取失败。'))
    reader.onerror = () => reject(new Error('WASM文件读取失败。'))
    reader.readAsArrayBuffer(file)
  })
}
async function pickFile(event: Event) {
  const target = event.target as HTMLInputElement, file = target.files?.[0]
  resetFile(); saved.value = null; message.value = ''; target.value = ''
  if (!file) return
  const version = fileGeneration
  fileBusy.value = true
  try {
    if (!file.name.toLowerCase().endsWith('.wasm')) throw new Error('请选择.wasm二进制文件。')
    if (file.size > BRAKE_WASM_MAX_BYTES) throw new Error('WASM文件不能超过24 KiB。')
    const raw = await readFile(file)
    if (disposed || fileGeneration !== version) return
    const value = await makeWasmBrakePlugin(raw)
    if (!disposed && fileGeneration === version) { wasm.value = value; wasmName.value = file.name }
  } catch (cause) {
    if (!disposed && fileGeneration === version) fileError.value = cause instanceof Error ? cause.message : String(cause)
  } finally { if (!disposed && fileGeneration === version) fileBusy.value = false }
}
function example() { resetTrial(); trialInput.value = JSON.stringify(makeBrakeTrialInput(), null, 2) }
async function trial() {
  if (!canTrial.value || !wasm.value) return
  resetTrial()
  const owned = new AbortController(), version = trialGeneration, plugin = wasm.value
  trialController = owned; trialBusy.value = true
  try {
    if (new TextEncoder().encode(trialInput.value).length > 1024 * 1024) throw new Error('测试输入不能超过1 MiB。')
    const value: unknown = JSON.parse(trialInput.value)
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('测试输入必须是标准制动JSON对象。')
    const result = await runBrakeWasm(plugin, value, owned.signal)
    if (!disposed && version === trialGeneration && !owned.signal.aborted) trialResult.value = result
  } catch (cause) {
    if (!disposed && version === trialGeneration && !owned.signal.aborted) trialError.value = cause instanceof Error ? cause.message : String(cause)
  } finally { if (trialController === owned) { trialController = null; if (!disposed) trialBusy.value = false } }
}
async function refresh() {
  if (disposed || busy.value) return
  const version = generation, owned = new AbortController()
  controller = owned; busy.value = true; error.value = ''
  try {
    const value = await api.listRunAlgorithms(owned.signal)
    if (!current(owned.signal, version)) return
    algorithms.value = value.algorithms.filter(item => item.type === 'control' && item.protocol === 'none' && item.params?.runtime === PID_RUNTIME)
    if (uncertain.value) message.value = '列表已刷新。请先核对已保存记录；选择现有算法可继续编辑，系统不会自动重发保存。'
  } catch (cause) { if (current(owned.signal, version)) error.value = cause instanceof Error ? cause.message : String(cause) }
  finally { if (controller === owned) controller = null; if (!disposed && generation === version) busy.value = false }
}
async function save() {
  if (blocked.value || !input.value.value) return
  if (selectedId.value !== '__new__' && (!editBaseline.value || editBaseline.value.id !== selectedId.value)) {
    error.value = '现有算法草稿尚未取得有效编辑版本，请重新选择并读取；未创建新算法。'
    loadInvalid.value = true
    return
  }
  const version = generation, owned = new AbortController(), payload = input.value.value
  const editing = editBaseline.value ? { ...editBaseline.value } : null
  controller = owned; busy.value = true; saving.value = true; writeInFlight = true; error.value = ''; message.value = ''; saved.value = null
  try {
    const value = editing ? await api.updateAlgorithm(editing.id, { name: payload.name, params: payload.params, contract: payload.contract, expectedVersion: editing.version }, owned.signal) : await api.createAlgorithm(payload, owned.signal)
    if (!current(owned.signal, version)) return
    if (!value.id || !Number.isInteger(value.version) || value.version < 1 || value.type !== 'control' || value.protocol !== 'none') throw new Error('算法保存回执缺少有效版本。')
    if (editing && (value.id !== editing.id || value.version < editing.version)) throw new Error('算法保存回执与原编辑版本不符，请刷新核对。')
    const actual = parsePidBaselineParameters(value.params)
    if (JSON.stringify(actual) !== JSON.stringify(payload.params)) throw new Error('算法保存回执参数与提交内容不符，请刷新核对。')
    algorithms.value = [...algorithms.value.filter(item => item.id !== value.id), value]
    selectedId.value = value.id; saved.value = value; editBaseline.value = { id: value.id, version: value.version }
    message.value = `已保存 ${value.id}@v${value.version}；仅显式创建并初始化的新Run使用此版本，现有Run绑定不变。`
    emit('saved', value)
    if (!props.ownership) emit('select', `${value.id}@v${value.version}`)
  } catch (cause) {
    if (current(owned.signal, version)) {
      error.value = cause instanceof Error ? cause.message : String(cause)
      uncertain.value = !(cause instanceof ApiResponseError && cause.status >= 400 && cause.status < 500)
    }
  } finally { if (controller === owned) { controller = null; writeInFlight = false; saving.value = false }; if (!disposed && generation === version) busy.value = false }
}
watch(() => props.sourceKey, () => {
  const writing = writeInFlight
  generation++; controller?.abort(); controller = null; busy.value = false; saving.value = false; writeInFlight = false; saved.value = null
  if (writing) uncertain.value = true
  error.value = '真实来源已变化，已忽略旧响应；请刷新算法列表核对后再保存。'
  resetTrial()
}, { flush: 'sync' })
watch(transport, () => resetTrial(), { flush: 'sync' })
watch(trialInput, () => resetTrial(), { flush: 'sync' })
onMounted(() => { void refresh() })
onBeforeUnmount(() => { disposed = true; generation++; fileGeneration++; controller?.abort(); fileController?.abort(); resetTrial() })
</script>

<template>
  <AwPanel title="制动算法配置" subtitle="CARLA官方PID功能基准 · 使用地图与Actor真值，非外部感知AI">
    <div class="braking-panel" data-testid="brake-algorithm-panel">
      <a href="/contracts/aw-hil-braking-1.0.schema.json" download="aw-hil-braking-1.0.schema.json" data-testid="braking-schema-download">下载制动API JSON Schema（输入 / 输出）</a>
      <div class="actions"><AwSelect :model-value="selectedId" :options="options" :disabled="busy || ownership" aria-label="制动配置算法" @update:model-value="choose" /><AwButton :disabled="busy" data-testid="braking-refresh" @click="refresh">刷新算法列表</AwButton></div>
      <label class="name">算法名称<AwInput v-model="name" :disabled="blocked" :maxlength="120" aria-label="制动算法名称" /></label>
      <label class="name">制动插件<AwSelect v-model="transport" :options="[{ value: 'builtin', label: '内置真值提前制动基准' }, { value: 'rest', label: '外部REST制动插件（需实际服务）' }, { value: 'wasm', label: '文件插件（.wasm）' }]" :clearable="false" :disabled="saving || fileBusy" aria-label="制动插件类型" /></label>
      <label v-if="transport === 'rest'" class="name">REST完整地址<AwInput v-model="endpoint" :disabled="blocked" aria-label="REST制动接口地址" /><span class="hint">使用 aw-hil.braking/1.0，输入为真实车辆/Actor状态；输出仅请求0–1制动。保存配置不连接服务，运行时按50 ms截止验证；无有效响应或异常按策略停车。</span></label>
      <div v-if="transport === 'wasm'" class="wasm-file" data-testid="braking-wasm-section">
        <div class="actions"><a href="/contracts/example-brake.wasm" download="example-brake.wasm" data-testid="braking-wasm-example">下载示例WASM</a><a href="/contracts/example-brake.c" download="example-brake.c">下载示例C源代码</a></div>
        <label>选择 / 替换文件（.wasm，最多24 KiB）<input type="file" accept=".wasm,application/wasm" data-testid="braking-wasm-file" :disabled="saving || fileBusy" @change="pickFile"></label>
        <p v-if="fileBusy" class="hint">正在读取并核验文件SHA-256…</p><p v-if="fileError" class="error" role="alert">{{ fileError }}</p>
        <p v-if="wasm" class="hint" data-testid="braking-wasm-identity">{{ wasmName }} · ABI {{ wasm.abi }}<br>SHA-256：{{ wasm.sha256 }}<br>文件与摘要会内嵌保存为不可变算法版本。</p>
        <p class="hint">以下为离线示例JSON，可编辑为标准aw-hil.braking/1.0输入。试运行时按当前时刻重算观测和截止时间，保留预算、最多50 ms；其余数据按原值。仅在浏览器隔离Worker中执行文件，不连接CARLA、不发车辆指令，也不代表现场性能验收。</p>
        <label>测试输入JSON（默认示例）<textarea v-model="trialInput" data-testid="braking-trial-input" aria-label="文件插件测试输入JSON" rows="10"></textarea></label>
        <div class="actions"><AwButton data-testid="braking-trial-example" @click="example">重新生成示例输入</AwButton><AwButton :disabled="!canTrial" data-testid="braking-trial-run" @click="trial">{{ trialBusy ? '文件试运行中…' : '试运行文件' }}</AwButton></div>
        <p v-if="trialError" class="error" role="alert" data-testid="braking-trial-error">{{ trialError }}</p>
        <div v-if="trialResult" class="trial-result" data-testid="braking-trial-result"><strong>实际插件输出 · {{ trialResult.elapsedMs.toFixed(2) }} ms（本次本地执行）</strong><pre>{{ JSON.stringify(trialResult.output, null, 2) }}</pre></div>
      </div>
      <label class="enable"><input v-model="form.enabled" type="checkbox" :disabled="blocked" data-testid="braking-enabled">启用可配提前制动</label>
      <div class="fields"><label v-for="field in fields" :key="field.key">{{ field.label }}<input v-model="form[field.key]" type="number" :min="field.min" :max="field.max" :step="field.step" :aria-label="field.label" :data-testid="`braking-${field.key}`" :disabled="blocked"></label></div>
      <p class="hint">提前制动距离=max(最小距离，车速×反应时间+车速²÷(2×减速度))。近距参与者、红黄灯等原强制安全停车保持全制动；关闭提前制动或调低力度均不能关闭这些保护。</p>
      <p v-if="ownership" class="warning">当前Run持有租约或执行结果未确认。请先在运行面板停车、对账并释放，再选择新配置。</p>
      <p v-if="uncertain" class="warning">保存结果未确认；请刷新列表并选择已保存算法核对，不会自动重发。</p>
      <p v-if="input.error" class="warning" role="status">{{ input.error }}</p><p v-if="error" class="error" role="alert">{{ error }}</p><p v-if="message" role="status">{{ message }}</p>
      <AwButton variant="primary" :disabled="blocked || !input.value" data-testid="braking-save" @click="save">保存版本并选入新Run</AwButton>
      <p v-if="saved" data-testid="braking-saved" class="hint">已选版本：{{ saved.id }}@v{{ saved.version }}。保存不启动仿真、不发送车辆指令；现有手动接管和Run停止仍使用原控制入口。</p>
    </div>
  </AwPanel>
</template>

<style scoped>
.braking-panel { display: flex; flex-direction: column; gap: 12px; }.actions { display: flex; flex-wrap: wrap; gap: 10px; }.actions :deep(.aw-select) { min-width: 240px; max-width: 420px; }.name { display: grid; gap: 6px; }.enable { display: flex; align-items: center; gap: 8px; }.fields { display: grid; grid-template-columns: repeat(auto-fit,minmax(160px,1fr)); gap: 12px; }.fields label { display: flex; flex-direction: column; gap: 6px; font-size: 12px; }.fields input { width: 100%; box-sizing: border-box; border: 1px solid var(--aw-color-border); border-radius: 4px; padding: 8px; color: var(--aw-color-text-primary); background: var(--aw-color-panel); }.fields input:disabled { opacity: .5; }.hint { color: var(--aw-color-text-secondary); font-size: 12px; line-height: 1.7; }.warning { color: var(--aw-color-warning); }.error { color: var(--aw-color-danger); }
.wasm-file { display: flex; flex-direction: column; gap: 10px; padding: 12px; border: 1px solid var(--aw-color-border); border-radius: 5px; min-width: 0; }.wasm-file label { display: grid; gap: 6px; font-size: 12px; }.wasm-file a { color: var(--aw-color-info); font-size: 12px; }.wasm-file textarea { width: 100%; box-sizing: border-box; resize: vertical; font: 12px/1.5 monospace; background: var(--aw-color-panel); color: var(--aw-color-text-primary); border: 1px solid var(--aw-color-border); padding: 8px; min-height: 150px; }.wasm-file .hint,.trial-result { overflow-wrap: anywhere; }.trial-result { font-size: 12px; }.trial-result pre { max-height: 280px; overflow: auto; white-space: pre-wrap; word-break: break-word; }
</style>
