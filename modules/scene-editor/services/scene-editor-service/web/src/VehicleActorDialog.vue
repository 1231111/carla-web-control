<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import AssetPreview from './AssetPreview.vue'
import VehicleDynamicsEditor from './VehicleDynamicsEditor.vue'
import OpenScenarioVehicleFields, { type OpenScenarioVehicleDraft } from './OpenScenarioVehicleFields.vue'
import StandardVehicleDefinitionEditor from './StandardVehicleDefinitionEditor.vue'
import { selfAuthoredSource } from './modelCreation'
import { AssetFailure, assetDocument, getAssetVersion, loadAssetBytes, loadProductionBundle, physicsLabels, readAssetFile, readonlyKeys, saveAssetDocument,
  validateAssetDocument, type ActorAssetDocument, type ActorAssetRecord, type AssetProductionBundle } from './assetTypes'
import { dynamicsModel, readVehicleDynamics } from './vehicleDynamics'
import { authoringWriteState, beginAuthoringCheck, beginAuthoringWrite, finishAuthoringCheck, finishAuthoringWrite, interruptAuthoringWrite,
  operationState, sameAuthoringValue, type AuthoringOperation } from './authoringWriteState'

const props = defineProps<{ asset?: ActorAssetRecord }>()
const emit = defineEmits<{ close: []; saved: [asset: ActorAssetRecord]; 'operation-state': [value: AuthoringOperation]; 'create-model': [] }>()
type Dimensions = { lengthM: number | null; widthM: number | null; heightM: number | null }
type Draft = Omit<ActorAssetDocument, 'dimensions' | 'collision' | 'openScenario'> & { dimensions: Dimensions; collision: { shape: string; dimensions: Dimensions; center: { x: number | null; y: number | null; z: number | null }; meshSha256?: string | null }; openScenario?: OpenScenarioVehicleDraft }
const dimensions = (): Dimensions => ({ lengthM: null, widthM: null, heightM: null })
const units: Record<string, string> = { wheelWidthM: 'm', corneringStiffness: 'N/rad', springRate: 'N/m', suspensionDampingRatio: '1' }
function blank(): Draft { return { schemaVersion: 'aw-hil.actor-asset/1', assetId: '', version: 1, kind: 'vehicle', blueprintId: '', name: '',
  dimensions: dimensions(), collision: { shape: '', dimensions: dimensions(), center: { x: null, y: null, z: null } },
  physics: readonlyKeys.map(key => ({ key, value: null, unit: units[key]!, source: '手工创建车辆，尚未取得原生回读', effect: 'unavailable', reason: '未取得该蓝图的原生轮胎或悬架回读；运行时不写入此字段' })),
  license: { name: '', reference: '' }, source: { fileName: '', sha256: '', origin: '' } } }
const draft = ref<Draft>(props.asset ? structuredClone(assetDocument(props.asset)) : blank()), expectedVersion = ref<number>()
const standardEditor = ref<InstanceType<typeof StandardVehicleDefinitionEditor>>()
const file = shallowRef<File | null>(null), preview = shallowRef<Uint8Array | null>(null), step = ref(0)
const sourceMode = ref<'self-authored' | 'external'>(!props.asset || props.asset.license.name === 'user-authored' ? 'self-authored' : 'external')
const sourceEvidenceLocked = computed(() => !!props.asset?.productionBundle && !file.value)
function documentForSave() {
  return sourceMode.value === 'self-authored' && !sourceEvidenceLocked.value
    ? { ...draft.value, ...selfAuthoredSource(draft.value.source) } : draft.value
}
const busy = ref(false), fileBusy = ref(false), loading = ref(false), error = ref(''), status = ref(''), locked = ref(false)
const childOperation = ref<AuthoringOperation>({ pending: false, unknown: false }), exitWarning = ref(false)
interface WriteTarget { document: ActorAssetDocument; productionBundle?: AssetProductionBundle }
const transaction = computed(() => reactive(authoringWriteState<WriteTarget>('vehicle-asset:' + draft.value.assetId)))
const knownChild = computed(() => operationState(reactive(authoringWriteState('vehicle-dynamics:' + draft.value.blueprintId))))
const operationPending = computed(() => busy.value || childOperation.value.pending || knownChild.value.pending || operationState(transaction.value).pending)
const unknown = computed(() => childOperation.value.unknown || knownChild.value.unknown || operationState(transaction.value).unknown)
const capacityBlocked = computed(() => transaction.value.phase === 'blocked' || reactive(authoringWriteState('vehicle-dynamics:' + draft.value.blueprintId)).phase === 'blocked')
const editLocked = computed(() => locked.value || operationPending.value || unknown.value || capacityBlocked.value)
watch(() => ({ pending: operationPending.value, unknown: unknown.value }), value => emit('operation-state', value), { immediate: true, flush: 'sync' })
const dialogHost = ref<HTMLElement>(), fileInput = ref<HTMLInputElement>(), controller = new AbortController()
const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
const stepTitles = ['模型与身份', '尺寸与碰撞', '动力学设计']
const readonlyParameters = computed(() => draft.value.physics.filter(p => readonlyKeys.includes(p.key)))
const modelSupported = computed(() => dynamicsModel(draft.value.blueprintId ?? '') !== null)
watch(() => knownChild.value.unknown, unresolved => { if (unresolved) step.value = 2 }, { immediate: true })
let revision = 0, closed = false
async function initialize() {
  if (!props.asset) return
  loading.value = true
  try {
    const latest = await getAssetVersion(props.asset.assetId, undefined, controller.signal)
    if (controller.signal.aborted) return
    if (latest.status !== 'active') throw new Error('车辆资产已退役，不能创建新版本')
    expectedVersion.value = latest.version; draft.value.version = latest.version + 1
    status.value = `以所选第 ${props.asset.version} 版为起点，保存为第 ${latest.version + 1} 版，旧版保持可追溯。`
  } catch (cause) { if (!controller.signal.aborted) { locked.value = true; error.value = cause instanceof Error ? cause.message : '读取当前车辆版本失败' } }
  finally { loading.value = false }
}
async function selectFile(event: Event) {
  const node = event.target as HTMLInputElement, selected = node.files?.[0]; node.value = ''
  if (!selected || busy.value) return
  const current = ++revision; fileBusy.value = true; error.value = ''; file.value = null; preview.value = null
  try {
    const inspected = await readAssetFile(selected)
    if (closed || current !== revision) return
    file.value = selected; preview.value = inspected.bytes; draft.value.source.fileName = selected.name; draft.value.source.sha256 = inspected.sha256
    status.value = '真实原件已读取并核对摘要。预览不改变模型比例、坐标或物理参数。'
  } catch (cause) { if (!closed && current === revision) error.value = cause instanceof Error ? cause.message : '车辆模型读取失败' }
  finally { if (current === revision) fileBusy.value = false }
}
function validateStep(index: number) {
  if (index === 0) {
    if (!draft.value.name.trim() || !/\p{Script=Han}/u.test(draft.value.name)) throw new Error('请填写包含中文的车辆名称')
    if (!/^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/.test(draft.value.assetId)) throw new Error('请填写有效的车辆资产编号')
    if (draft.value.blueprintId !== null && !draft.value.blueprintId.trim()) throw new Error('请选择或填写目标 CARLA 车辆蓝图')
    if (!file.value && !props.asset) throw new Error('请选择真实的车辆 GLB 原件')
    if (sourceMode.value === 'external' && ![draft.value.license.name, draft.value.license.reference, draft.value.source.origin].every(v => v.trim())) throw new Error('请补全外部模型来源及使用授权信息')
    documentForSave()
  } else if (index === 1) {
    if (standardEditor.value) {
      const standard = standardEditor.value.serialize()
      if (standard) draft.value.standardDefinition = standard
      else delete draft.value.standardDefinition
    }
    validateAssetDocument(documentForSave())
  }
}
function navigate(target: number) {
  if (operationPending.value || unknown.value) return
  error.value = ''
  try { for (let i = 0; i < target; i++) validateStep(i); step.value = target }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '请补全当前步骤' }
}
function changePhysicsEffect(index: number, value: string) {
  const parameter = readonlyParameters.value[index]!
  parameter.effect = value as 'read-only' | 'unavailable'
  if (value === 'unavailable') parameter.value = null
}
function changeBlueprint() {
  delete draft.value.dynamicsProfile
  status.value = modelSupported.value ? '目标蓝图已改变，请重新选择同蓝图动力学档案。原件和设计数值未据此推断。'
    : '此蓝图尚未接入原生动力学，可登记待接入资产。不会套用其他车型参数，完成精确原生资产与动力学绑定前不能正式运行。'
}
async function save() {
  if (operationPending.value || unknown.value || capacityBlocked.value || fileBusy.value || loading.value || locked.value) return
  error.value = ''
  try { validateStep(0); validateStep(1); if (modelSupported.value && !draft.value.dynamicsProfile) throw new Error('请先选择或创建同蓝图的动力学档案') }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '车辆设计未完整'; return }
  const document = validateAssetDocument(documentForSave()), state = transaction.value
  const target: WriteTarget = { document, ...(props.asset?.productionBundle && props.asset.source.sha256 === document.source.sha256 ? { productionBundle: props.asset.productionBundle } : {}) }
  let generation: number | undefined
  busy.value = true; status.value = document.dynamicsProfile ? '正在核对动力学版本、上传原件并保存车辆资产…' : '正在上传原件并登记待接入车辆资产；尚不能正式运行…'
  try {
    if (document.dynamicsProfile) {
      const dynamics = await readVehicleDynamics(document.dynamicsProfile, controller.signal)
      if (dynamics.blueprintId !== document.blueprintId) throw new Error('车辆蓝图与动力学档案不一致，不能保存')
    }
    if (closed || controller.signal.aborted) return
    generation = beginAuthoringWrite(state, target)
    const back = await saveAssetDocument(document, file.value, expectedVersion.value, controller.signal)
    if (finishAuthoringWrite(state, generation, 'confirmed') && !closed) emit('saved', back)
  } catch (cause) {
    const message = cause instanceof Error ? cause.message : '车辆保存未确认', uncertain = generation !== undefined && (cause instanceof AssetFailure ? cause.outcomeUnknown : true)
    if (generation !== undefined) finishAuthoringWrite(state, generation, uncertain ? 'unknown' : 'rejected', message)
    if (!closed && !controller.signal.aborted) { error.value = message; status.value = uncertain ? '保存结果未知，提交目标在本会话保留；请只读核对，禁止重复提交。' : '保存未完成，已保留当前车辆设计。' }
  } finally { busy.value = false }
}
async function reconcile() {
  const state = transaction.value
  if (state.phase !== 'unknown') return
  const target = state.target!, generation = beginAuthoringCheck(state)
  try {
    const row = await getAssetVersion(target.document.assetId, target.document.version, controller.signal)
    if (!sameAuthoringValue(assetDocument(row), target.document)) throw new Error('精确资产版本与原提交目标不一致')
    await loadAssetBytes(row, controller.signal)
    if (target.productionBundle) {
      if (!row.productionBundle || !['sha256','previewSha256','fbxSha256','manifestSha256','profileSha256','sourceSha256','bytes'].every(key => row.productionBundle![key as keyof AssetProductionBundle] === target.productionBundle![key as keyof AssetProductionBundle])) throw new Error('精确版本的制作包与原目标不一致')
      await loadProductionBundle(row, controller.signal)
    }
    if (finishAuthoringCheck(state, generation, true, '原提交精确版本与原件已独立读回确认') && !closed) emit('saved', row)
  } catch (cause) { finishAuthoringCheck(state, generation, false, (cause instanceof Error ? cause.message : '核对未完成') + '；未找到不表示未执行，未知锁保留') }
}
function close() { if (operationPending.value) return; if (unknown.value) exitWarning.value = true; else emit('close') }
function keys(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); close(); return }
  if (event.key !== 'Tab') return
  const nodes = [...dialogHost.value!.querySelectorAll<HTMLElement>('button,input,select,a[href],[tabindex="0"]')].filter(node => !node.matches(':disabled') && node.getClientRects().length)
  const first = nodes[0], last = nodes[nodes.length - 1]; if (!first) { event.preventDefault(); return }
  if (event.shiftKey && (document.activeElement === first || document.activeElement === dialogHost.value)) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && (document.activeElement === last || document.activeElement === dialogHost.value)) { event.preventDefault(); first.focus() }
}
onMounted(async () => { await nextTick(); dialogHost.value?.focus(); void initialize() })
onBeforeUnmount(() => { closed = true; revision++; interruptAuthoringWrite(transaction.value); controller.abort(); if (previousFocus?.isConnected) previousFocus.focus() })
</script>
<template>
  <div class="vehicle-scrim"><section ref="dialogHost" class="vehicle-dialog" role="dialog" aria-modal="true" aria-labelledby="vehicle-create-title" tabindex="-1" @keydown="keys">
    <header><div><h2 id="vehicle-create-title">{{ asset ? '车辆参与者 · 设计新版本' : '导入车辆模型并配置参与者' }}</h2><p>真实模型、几何碰撞与版本化动力学组成车辆设计。保存后须在资产库完成坐标审核，审核通过的精确版本才能添加到场景。</p></div><button type="button" aria-label="关闭车辆创建" :disabled="operationPending" @click="close">×</button></header>
    <nav aria-label="车辆创建步骤"><button v-for="(title,index) in stepTitles" :key="title" :class="{active:step===index}" :aria-current="step === index ? 'step' : undefined" type="button" :disabled="operationPending || unknown || loading" @click="navigate(index)"><span>{{ index + 1 }}</span>{{ title }}</button></nav>
    <div class="body"><div class="model-preview"><AssetPreview v-if="preview || asset" :asset="preview ? null : asset" :bytes="preview"/><div v-else class="preview-empty">选择真实 GLB 后显示模型预览</div><p class="hint">预览显示上传原件；模型按制作模板的轴向、原点和米制单位导出。页面不通过自动缩放或居中修改物理几何。</p><dl><dt>资产版本</dt><dd>{{ draft.version }}</dd><dt>源文件</dt><dd>{{ draft.source.fileName || '未选择' }}</dd><dt>文件摘要</dt><dd class="hash">{{ draft.source.sha256 || '待读取原件' }}</dd><dt>状态</dt><dd>制作设计 · CARLA 导入及动力学实效待验证</dd></dl></div>
      <div class="fields">
        <section v-if="step===0" class="step"><h3>模型、身份与来源</h3><p class="hint">还没有模型文件？<button type="button" :disabled="editLocked || fileBusy" @click="emit('create-model')">从零创建车辆模型</button> 自主建模不需要先上传原件。</p><div class="two"><label>中文车辆名称<input v-model="draft.name" :disabled="editLocked" maxlength="128" placeholder="例如 测试车辆一号"/></label><label>车辆资产编号<input v-model="draft.assetId" :readonly="!!asset" :disabled="editLocked" maxlength="128"/></label><label class="wide">目标 CARLA 蓝图<input aria-label="目标 CARLA 蓝图" v-model="draft.blueprintId" list="vehicle-blueprints" :disabled="editLocked" placeholder="选择已接入车型或填写实际蓝图" @change="changeBlueprint"/><datalist id="vehicle-blueprints"><option value="vehicle.tesla.model3">Tesla Model 3</option><option value="vehicle.nissan.patrol">Nissan Patrol</option></datalist></label><label class="wide">模型来源<select aria-label="模型来源" v-model="sourceMode" :disabled="editLocked || sourceEvidenceLocked"><option value="self-authored">自主制作的模型</option><option value="external">导入外部模型</option></select></label><p v-if="sourceMode==='self-authored'" class="wide hint">自主制作不需要外部许可证。保存表示确认此模型由你自行制作，系统记录与原件绑定的制作声明。</p><template v-else><label class="wide">原件来源<input v-model="draft.source.origin" :disabled="editLocked || sourceEvidenceLocked" placeholder="外部模型来源网址或授权记录"/></label><label>许可证名称<input v-model="draft.license.name" :disabled="editLocked || sourceEvidenceLocked"/></label><label>许可证依据<input v-model="draft.license.reference" :disabled="editLocked || sourceEvidenceLocked" placeholder="外部模型实际使用授权"/></label></template></div><input ref="fileInput" type="file" accept=".glb,model/gltf-binary" hidden @change="selectFile"/><button type="button" class="upload" :disabled="editLocked || fileBusy" @click="fileInput?.click()">{{ fileBusy ? '读取模型中…' : file || asset ? '更换实际车辆 GLB' : '选择实际车辆 GLB' }}</button><p class="hint">原件须为自包含 glTF 2.0 二进制，最多 128 MiB。蓝图标识为目标引用，登记不会创建 CARLA 蓝图。已接入动力学车型限定为 Model 3 和 Patrol。</p></section>
        <section v-else-if="step===1" class="step"><h3>米制尺寸与碰撞声明</h3><p class="hint">填写来自建模档案或测量记录的尺寸，坐标与导出模板保持一致。碰撞声明保存后仍需引擎导入回读。</p><h4>车身几何（米）</h4><div class="triple"><label>长度<input v-model.number="draft.dimensions.lengthM" type="number" step="any" :disabled="editLocked"/></label><label>宽度<input v-model.number="draft.dimensions.widthM" type="number" step="any" :disabled="editLocked"/></label><label>高度<input v-model.number="draft.dimensions.heightM" type="number" step="any" :disabled="editLocked"/></label></div><label class="stack">碰撞体形状<select aria-label="碰撞体形状" v-model="draft.collision.shape" :disabled="editLocked" @change="!['convex-hull','mesh'].includes(draft.collision.shape) && (draft.collision.meshSha256 = undefined)"><option disabled value="">选择已制作的碰撞形状</option><option value="box">长方体</option><option value="capsule">胶囊体</option><option value="convex-hull">凸包网格</option><option value="mesh">网格</option></select></label><div class="triple"><label>碰撞长度<input v-model.number="draft.collision.dimensions.lengthM" type="number" step="any" :disabled="editLocked"/></label><label>碰撞宽度<input v-model.number="draft.collision.dimensions.widthM" type="number" step="any" :disabled="editLocked"/></label><label>碰撞高度<input v-model.number="draft.collision.dimensions.heightM" type="number" step="any" :disabled="editLocked"/></label><label>中心东坐标<input v-model.number="draft.collision.center.x" type="number" step="any" :disabled="editLocked"/></label><label>中心北坐标<input v-model.number="draft.collision.center.y" type="number" step="any" :disabled="editLocked"/></label><label>中心高程<input v-model.number="draft.collision.center.z" type="number" step="any" :disabled="editLocked"/></label></div><label v-if="['convex-hull','mesh'].includes(draft.collision.shape)" class="stack">碰撞网格摘要<input v-model="draft.collision.meshSha256" :disabled="editLocked"/></label><p class="hint">扩展标准车辆定义与 OpenSCENARIO 车辆字段分别保存，不自动转换或替代。</p><StandardVehicleDefinitionEditor ref="standardEditor" v-model="draft.standardDefinition" :model-sha256="draft.source.sha256" :disabled="editLocked"/><h4>轮胎与悬架原始参数记录</h4><details v-for="(parameter,index) in readonlyParameters" :key="parameter.key"><summary>{{ physicsLabels[parameter.key] }} · {{ parameter.effect === 'unavailable' ? '未接入' : '只读记录' }}</summary><div class="two"><label>记录状态<select :aria-label="`${physicsLabels[parameter.key]}记录状态`" :value="parameter.effect" :disabled="editLocked" @change="changePhysicsEffect(index, ($event.target as HTMLSelectElement).value)"><option value="unavailable">未接入</option><option value="read-only">有来源的只读值</option></select></label><label>数值（{{ parameter.unit }}）<input v-model.number="parameter.value" type="number" step="any" :disabled="editLocked || parameter.effect === 'unavailable'"/></label><label class="wide">来源<input v-model="parameter.source" :disabled="editLocked"/></label><label class="wide">原因<input v-model="parameter.reason" :disabled="editLocked"/></label></div></details><p class="hint">上述四项不能经 CARLA 运行时写入；没有原生数据时保持未接入并省略数值。其他历史资产说明保留，原生参数写入以绑定的动力学档案为准。</p></section>
        <section v-else class="step"><h3>{{ modelSupported ? '绑定车辆动力学设计' : '登记待接入车辆资产' }}</h3><p v-if="!modelSupported" class="hint" role="status">此蓝图尚未接入原生动力学，允许登记真实模型、几何与许可为待接入资产。页面不会绑定其他车型参数；完成该蓝图的精确原生资产与动力学绑定及审核前，不能正式运行。</p><p v-else class="hint">选择已有精确版本，或按车型与目标 CARLA 版本手工设计。修改档案后需保存车辆新版本；场景实例继承此绑定。</p><VehicleDynamicsEditor v-if="modelSupported || draft.dynamicsProfile" :blueprint-id="draft.blueprintId ?? ''" v-model="draft.dynamicsProfile" :disabled="busy || locked || operationState(transaction).unknown || !modelSupported" @operation-state="childOperation = $event"/><p class="hint">档案保存仅持久化设计。质量、质心、轮胎、悬架和制动的真实效果仍需正式运行时逐字段应用、回读及恢复验证。</p></section>
        <OpenScenarioVehicleFields v-if="step===1" v-model="draft.openScenario" :disabled="editLocked"/>
      </div></div>
    <p v-if="error" class="error" role="alert">{{ error }}</p><p v-if="status" class="status" role="status">{{ status }}</p>
    <p v-if="capacityBlocked" role="alert" class="error">当前编辑登记不可用，未受理写入。请先核对已有未决目标，或关闭后重新打开已回收的编辑句柄。</p><section v-if="transaction.phase === 'unknown' || transaction.phase === 'checking'" class="status"><b>车辆写入结果未知</b><p>{{ transaction.detail }}</p><textarea aria-label="车辆未决提交目标" readonly :value="JSON.stringify(transaction.target,null,2)"/><button :disabled="operationPending" @click="reconcile">只读核对车辆精确版本</button></section><section v-if="exitWarning" class="status" role="alert"><p>仍有未决写入。退出不会认定成功或失败，也不会解除本会话的未知锁。重新打开同一目标后继续只读核对。</p><button @click="exitWarning=false">继续核对</button><button @click="emit('close')">确认退出并保留未决记录</button></section>
    <footer><span>第 {{ step + 1 }} / 3 步 · {{ draft.name || '未命名车辆' }}</span><button type="button" :disabled="operationPending" @click="close">取消</button><button v-if="step>0" type="button" :disabled="operationPending || unknown || loading" @click="navigate(step-1)">上一步</button><button v-if="step<2" type="button" class="primary" :disabled="editLocked || fileBusy || loading" @click="navigate(step+1)">下一步</button><button v-else type="button" class="primary" :disabled="editLocked || fileBusy || loading" @click="save">{{ busy ? '保存与核验中…' : modelSupported ? '创建车辆并独立读回' : '登记待接入车辆并独立读回' }}</button></footer>
  </section></div>
</template>
<style scoped>
.vehicle-scrim{position:fixed;inset:0;z-index:48;background:#06121ecc;display:flex;align-items:center;justify-content:center}.vehicle-dialog{width:1120px;max-width:calc(100vw - 32px);max-height:calc(100vh - 32px);display:flex;flex-direction:column;border:1px solid #355467;border-radius:12px;background:#10212e;color:#dbeaf2;box-shadow:0 18px 80px #0008;font-size:12px}header{display:flex;justify-content:space-between;gap:20px;padding:20px 24px 14px}h2{font-size:19px;margin:0}header p{font-size:12px;line-height:1.7;color:#91acbc;margin:7px 0 0}button,input,select{box-sizing:border-box;font:inherit;border:1px solid #3b5a6f;border-radius:6px;background:#1b374a;color:#e2eef6;padding:8px;min-width:0}button{cursor:pointer}button:disabled,input:disabled,select:disabled{opacity:.45;cursor:default}header>button{font-size:20px;align-self:flex-start;padding:0 5px;background:transparent;border-color:transparent}nav{display:flex;gap:10px;padding:0 24px 16px;border-bottom:1px solid #2d4657}nav button{display:flex;align-items:center;gap:8px;border-color:transparent;background:transparent;color:#91acbb}nav .active{background:#17496a;color:#eaf6ff;border-color:#356d90}nav span{width:19px;height:19px;display:grid;place-items:center;border:1px solid #41667d;border-radius:50%;font-size:10px}.body{display:grid;grid-template-columns:330px minmax(0,1fr);gap:20px;min-height:0;overflow:auto;padding:18px 24px}.model-preview{min-width:0;position:sticky;top:0;align-self:start}.model-preview :deep(.preview-frame){height:270px;min-height:270px}.preview-empty{height:270px;display:grid;place-items:center;background:#152e40;border:1px dashed #426177;border-radius:8px;color:#86a7bb;font-size:12px}.hint{font-size:11px;line-height:1.8;color:#91acbc}.hash{font-size:10px;overflow-wrap:anywhere}dl{font-size:11px;line-height:1.7}dt{color:#8da7b7;margin-top:9px}dd{margin:2px 0;color:#bdcfdb;overflow-wrap:anywhere}.fields{min-width:0}.step h3{font-size:15px;font-weight:500;margin:0 0 15px}.step h4{font-size:12px;font-weight:500;margin:18px 0 10px}.two{display:grid;grid-template-columns:1fr 1fr;gap:13px 18px}.two label,.triple label,.stack{display:flex;flex-direction:column;gap:6px;font-size:11px;color:#b2c8d5}.two input,.two select,.triple input{width:100%}.wide{grid-column:1/-1}.triple{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}.stack{margin:16px 0}.upload{width:100%;padding:12px;border-style:dashed;margin-top:17px;background:#17364b}details{border-top:1px solid #2b475a;margin-top:12px;padding-top:10px}summary{cursor:pointer;color:#a9c2d2;font-size:11px;margin-bottom:10px}footer{display:flex;align-items:center;justify-content:flex-end;gap:9px;padding:15px 24px 18px;border-top:1px solid #2b4558}footer>span{margin-right:auto;color:#8da9ba;font-size:11px}.primary{background:#1d73a5;border-color:#399ac4}.error,.status{margin:0 24px 12px;font-size:11px;line-height:1.7;overflow-wrap:anywhere}.error{color:#ffc5b6}.status{color:#95b2c3}@media(max-width:850px){.body{grid-template-columns:240px minmax(0,1fr);gap:14px;padding:16px}.two{grid-template-columns:1fr}.wide{grid-column:auto}header,nav,footer{padding-left:16px;padding-right:16px}.triple{grid-template-columns:1fr 1fr}.model-preview :deep(.preview-frame),.preview-empty{height:230px;min-height:230px}}@media(max-width:650px){.body{display:flex;flex-direction:column}.model-preview{position:static;align-self:auto}.model-preview :deep(.preview-frame),.preview-empty{height:220px;min-height:220px}.model-preview dl{display:none}.model-preview>.hint{margin-bottom:0}nav{gap:3px;padding-bottom:10px}nav button{padding:7px;font-size:10px}footer{flex-wrap:wrap}footer>span{width:100%}}
</style>
