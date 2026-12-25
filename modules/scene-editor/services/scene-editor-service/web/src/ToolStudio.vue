<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef } from 'vue'
import { onBeforeRouteLeave, useRouter } from 'vue-router'
import AssetPreview from './AssetPreview.vue'
import BlenderAssetDialog from './BlenderAssetDialog.vue'
import { modelCreationPath } from './modelCreation'
import { AssetFailure, assetDocument, assetKindLabels, getAssetVersion, loadAssetBytes, loadProductionBundle, saveAssetDocument, type ActorAssetDocument, type AssetProductionBundle } from './assetTypes'
import type { BlenderCandidate } from './blenderAssets'
import { prepareBlenderRegistration, readOpenTools, type OpenTool } from './toolIntegration'
import { authoringWriteState, beginAuthoringCheck, beginAuthoringWrite, finishAuthoringCheck, finishAuthoringWrite, interruptAuthoringWrite, operationState, sameAuthoringValue, writeBlocked } from './authoringWriteState'

const tools = shallowRef<OpenTool[]>([]), loading = ref(false), making = ref(false), registering = ref(false)
const candidate = shallowRef<BlenderCandidate | null>(null), preview = shallowRef<Uint8Array | null>(null)
const error = ref(''), message = ref('正在核查已配置的开源工具…'), registeredId = ref('')
type ModelKind = 'vehicle' | 'pedestrian' | 'traffic-light'
const modelKinds: ModelKind[] = ['vehicle', 'pedestrian', 'traffic-light'], initialKind = ref<ModelKind>()
interface RegistrationTarget { document: ActorAssetDocument; bundle: Pick<AssetProductionBundle, 'sha256' | 'previewSha256' | 'fbxSha256' | 'manifestSha256' | 'profileSha256' | 'sourceSha256' | 'bytes'> }
const transaction = authoringWriteState<RegistrationTarget>('tool-asset-registration')
const registrationLocked = computed(() => writeBlocked(transaction)), unknown = computed(() => operationState(transaction).unknown)
const pending = computed(() => registering.value || operationState(transaction).pending)
const routeExit = ref<string | null>(null), router = useRouter(); let allowExit = false
const identity = reactive({ assetId: '', name: '', blueprintId: '' })
const statusLabels = { ready: '工具已核验可用', 'not-configured': '未配置', unavailable: '不可用', busy: '占用中' }
const toolLabels = { roadgen: '道路生成', blender: '模型制作', scenariogeneration: '标准场景生成', esmini: '离线场景校验' }
const sources: Record<OpenTool['id'], string> = {
  roadgen: 'https://github.com/autowarefoundation/roadgen', blender: 'https://www.blender.org',
  scenariogeneration: 'https://github.com/pyoscx/scenariogeneration', esmini: 'https://github.com/esmini/esmini',
}
let statusController: AbortController | undefined, registrationController: AbortController | undefined
let revision = 0, closed = false
function openModel(kind: ModelKind) { if (pending.value || registrationLocked.value) return; void navigate(modelCreationPath(kind)) }
function processExistingModel() { if (pending.value || registrationLocked.value) return; initialKind.value = undefined; making.value = true }
function beforeUnload(event: BeforeUnloadEvent) { if (pending.value || unknown.value) { event.preventDefault(); event.returnValue = '' } }
onBeforeRouteLeave(to => {
  if (allowExit) { allowExit = false; return true }
  if (pending.value) { error.value = '资产登记正在核验中，请等待原操作完成后再离开'; return false }
  if (unknown.value) { routeExit.value = to.fullPath; return false }
  return true
})
function navigate(path: string) { void router.push(path) }
async function confirmExit() { const target = routeExit.value; if (!target) return; allowExit = true; routeExit.value = null; await router.push(target) }

async function refreshTools() {
  statusController?.abort(); const controller = statusController = new AbortController(); loading.value = true; error.value = ''
  try {
    const result = await readOpenTools(controller.signal)
    if (closed || controller.signal.aborted) return
    tools.value = result
    message.value = '工具状态已核查。道路生成与资产制作使用各自真实工具链。'
  } catch (cause) {
    if (!closed && !controller.signal.aborted) { tools.value = []; error.value = cause instanceof Error ? cause.message : '工具服务未连接' }
  } finally { if (!closed && !controller.signal.aborted) loading.value = false }
}
async function acceptCandidate(value: BlenderCandidate) {
  if (pending.value || registrationLocked.value) return
  const current = ++revision
  making.value = false; error.value = ''; registeredId.value = ''
  candidate.value = null; preview.value = null
  try {
    const bytes = new Uint8Array(await value.file.arrayBuffer())
    if (closed || current !== revision) return
    candidate.value = value; preview.value = bytes
    identity.assetId = ''; identity.name = ''; identity.blueprintId = ''
    message.value = '完整候选包已核验。补充资产身份后，由主平台保存原件、完整包并独立读回。'
  } catch { if (!closed && current === revision) error.value = '无法读取候选预览，请重新打开制作流程' }
}
async function register() {
  if (!candidate.value || registering.value || registrationLocked.value || registeredId.value) return
  const current = candidate.value, controller = registrationController = new AbortController()
  registering.value = true; error.value = ''; message.value = '正在保存原件、完整候选包及资产版本，写入不会自动重试…'
  let generation: number | undefined
  try {
    const ready = await prepareBlenderRegistration(current, { ...identity }, controller.signal)
    if (closed || controller.signal.aborted || candidate.value !== current) return
    const { bytes, ...bundle } = ready.bundle
    const target: RegistrationTarget = { document: ready.document, bundle: { ...bundle, bytes: bytes.length } }
    generation = beginAuthoringWrite(transaction, target)
    const result = await saveAssetDocument(ready.document, ready.file, undefined, controller.signal, ready.bundle)
    if (!finishAuthoringWrite(transaction, generation, 'confirmed') || closed) return
    registeredId.value = result.assetId
    message.value = '资产版本、GLB 和完整候选包已由主平台保存并独立读回，可进入资产库核对。'
  } catch (cause) {
    if (generation !== undefined) finishAuthoringWrite(transaction, generation, cause instanceof AssetFailure && !cause.outcomeUnknown ? 'rejected' : 'unknown', cause instanceof Error ? cause.message : '登记未确认')
    if (!closed && !controller.signal.aborted) {
      error.value = cause instanceof Error ? cause.message : '资产登记未完成'
      message.value = unknown.value ? '写入结果待核对，已锁定重复提交和更换候选' : '登记未完成，请检查资料或主平台权限'
    }
  } finally { registering.value = false }
}
async function reconcile() {
  if (transaction.phase !== 'unknown' || registering.value) return
  const target = transaction.target!, generation = beginAuthoringCheck(transaction), controller = registrationController = new AbortController()
  registering.value = true; error.value = ''
  try {
    const row = await getAssetVersion(target.document.assetId, target.document.version, controller.signal)
    if (!sameAuthoringValue(assetDocument(row), target.document)) throw new Error('精确资产版本与原提交文档不一致')
    const bundle = row.productionBundle
    if (!bundle || !Object.entries(target.bundle).every(([key, value]) => bundle[key as keyof AssetProductionBundle] === value)) throw new Error('精确版本制作包与原提交目标不一致')
    await loadAssetBytes(row, controller.signal); await loadProductionBundle(row, controller.signal)
    if (closed || controller.signal.aborted) return
    if (finishAuthoringCheck(transaction, generation, true, '精确文档、GLB及完整ZIP已独立读回')) { registeredId.value = row.assetId; message.value = '原提交精确版本及原件、制作包已独立读回确认。' }
  } catch (cause) { finishAuthoringCheck(transaction, generation, false, (cause instanceof Error ? cause.message : '只读核对未完成') + '；未找到不表示未执行，未知锁保留') }
  finally { registering.value = false }
}
onMounted(() => { window.addEventListener('beforeunload', beforeUnload); void refreshTools() })
onBeforeUnmount(() => { closed = true; revision++; interruptAuthoringWrite(transaction); window.removeEventListener('beforeunload', beforeUnload); statusController?.abort(); registrationController?.abort() })
</script>

<template>
  <main class="tool-studio">
    <section v-if="routeExit" class="exit-scrim"><div role="dialog" aria-modal="true" aria-label="工具登记未决离开确认" class="panel"><h2>仍有登记结果未知</h2><p>离开保留本会话原提交目标，不代表成功或失败；重开后只能只读核对，禁止重发。</p><p>硬刷新或关闭标签会结束本页面内存登记，请先核对主平台。</p><button @click="routeExit=null">继续核对</button><button @click="confirmExit">确认离开并保留未决记录</button></div></section>
    <header class="top"><a href="/compose" @click.prevent="navigate('/compose')">〈 场景编辑</a><h1>开源制作工具</h1><nav><a href="/roads" @click.prevent="navigate('/roads')">道路制作</a><a href="/compose" @click.prevent="navigate('/compose')">场景编排</a><a href="/assets" @click.prevent="navigate('/assets')">资产库</a></nav><button :disabled="loading" @click="refreshTools">{{ loading ? '正在核查' : '刷新工具状态' }}</button></header>
    <section class="tools" aria-label="开源工具状态">
      <article v-for="tool in tools" :key="tool.id" class="tool-card"><div><a :href="sources[tool.id]" target="_blank" rel="noreferrer">{{ toolLabels[tool.id] }} · {{ tool.name }}</a><span :class="['tool-status', tool.status]">{{ statusLabels[tool.status] }}</span></div><p>版本 {{ tool.version || '未确认' }} · {{ tool.license }}</p><small>{{ tool.detail }}</small><a v-if="tool.id === 'roadgen'" class="tool-entry" href="/roads" @click.prevent="navigate('/roads')">进入道路生成与几何编辑 →</a></article>
      <p v-if="!tools.length && !loading" class="empty">工具服务尚未返回可核验状态</p>
    </section>
    <section class="workspace">
      <article class="panel authoring"><p class="eyebrow">自主建模 · Blender</p><h2>车辆、行人和交通灯</h2><p>从零创建车辆、行人和交通灯，进入建模工作台后可用参数生成，或打开 Blender 手工制作。自主制作无需外部许可证，也不需要先选择 GLB / FBX。</p><div class="model-entries"><button v-for="kind in modelKinds" :key="kind" class="primary" :disabled="pending || registrationLocked" @click="openModel(kind)">{{ assetKindLabels[kind] }}模型制作</button><button :disabled="pending || registrationLocked" @click="processExistingModel">处理已审核的已有模型</button></div><p class="boundary">已有模型处理：原件上限 128 MiB，完整包上限 256 MiB。外部模型保留真实来源与授权，自主模型记录制作声明；均须完成部件与坐标审核。当前通用转换和障碍物制作未开放；工具可用不代表已接入 CARLA。</p></article>
      <article class="panel authoring"><p class="eyebrow">roadgen · 道路生成与场景编排</p><h2>从真实道路组织场景</h2><p>道路页支持六类模板参数和尺寸控制点编辑。校验后的真实 OpenDRIVE 可交接到编排画布，再放置已登记资产。</p><div class="links"><a href="/roads" @click.prevent="navigate('/roads')">进入道路制作 →</a><a href="/compose" @click.prevent="navigate('/compose')">进入场景编排 →</a><a href="/assets" @click.prevent="navigate('/assets')">管理车辆和资产 →</a></div><p class="boundary">道路与模型预览不表示 CARLA 已加载。车辆蓝图、动力学效果和引擎回读须另行核验。</p></article>
    </section>
    <section v-if="candidate" class="candidate-panel panel">
      <AssetPreview :bytes="preview" class="candidate-preview" />
      <div class="registration"><h2>登记制作候选</h2><dl><dt>制作类型</dt><dd>{{ assetKindLabels[candidate.document.kind] }}</dd><dt>许可</dt><dd>{{ candidate.document.license.name }}</dd><dt>包摘要</dt><dd class="hash">{{ candidate.packageSha256 }}</dd></dl><fieldset :disabled="pending || registrationLocked || !!registeredId"><label>中文名称<input v-model="identity.name" maxlength="128" /></label><label>资产编号<input v-model="identity.assetId" maxlength="128" /></label><label>目标蓝图标识<input v-model="identity.blueprintId" maxlength="128" placeholder="待引擎核验的蓝图标识" /></label></fieldset><button class="primary" :disabled="pending || registrationLocked || !!registeredId" @click="register">{{ registering ? '正在保存并核对…' : registeredId ? '已登记并核对' : '保存到主平台资产库' }}</button><a v-if="registeredId || unknown" class="tool-entry" href="/assets" @click.prevent="navigate('/assets')">进入资产库核对 →</a><p class="boundary">许可、来源、尺寸和碰撞证据沿用完整制作包。未接入的车辆物理参数保持未接入，不根据外观推定数值；无精确原生资产与动力学绑定的车辆不能正式运行。</p></div>
    </section>
    <section v-if="unknown || transaction.phase==='blocked'" class="panel unresolved"><h2>{{ unknown ? '资产登记结果未知' : '登记暂不可用' }}</h2><p>{{ transaction.detail }}</p><template v-if="transaction.target"><p>原目标：{{ transaction.target.document.assetId }} · 第 {{ transaction.target.document.version }} 版。重开页面不会解除锁；未找到不证明未执行。</p><textarea aria-label="工具登记未决目标" readonly :value="JSON.stringify(transaction.target,null,2)"/><button :disabled="pending" @click="reconcile">只读核对精确版本与原件</button></template></section>
    <footer><span role="status">{{ message }}</span><p v-if="error" role="alert">{{ error }}</p></footer>
    <BlenderAssetDialog v-if="making" :initial-kind="initialKind" @close="making = false" @register="acceptCandidate" @create-model="openModel" />
  </main>
</template>

<style scoped>
.tool-studio{min-height:100dvh;box-sizing:border-box;background:#09131d;color:#e8f2f7;font-family:"Microsoft YaHei",system-ui,sans-serif;padding:24px clamp(16px,3vw,48px)}.top,.tools,.workspace,.candidate-panel,footer{width:min(1440px,100%);margin-left:auto;margin-right:auto}.top{min-height:58px;margin-bottom:18px;display:flex;align-items:center;gap:18px}.top h1{font-size:21px;margin:0}.top>a,.top nav a{color:#b7cfdb;text-decoration:none;font-size:13px}.top nav{display:flex;gap:18px}.top>button{margin-left:auto}button{background:#1a3546;color:#e9f2f6;border:1px solid #31566b;padding:9px 13px;border-radius:7px;cursor:pointer;font:inherit;font-size:12px}button:hover:not(:disabled){background:#24516a}button:disabled{opacity:.45;cursor:default}.primary{background:#1977a9;border-color:#3b9ccc;margin-top:10px}.tools{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-bottom:20px}.tool-card,.panel{background:#102431;border:1px solid #29495b;border-radius:10px;box-sizing:border-box}.tool-card{padding:16px}.tool-card>div{display:flex;justify-content:space-between;gap:10px}.tool-card>div>a{color:#d8edf6;text-decoration:none;font-size:14px}.tool-status{color:#efd08b;font-size:10px;white-space:nowrap}.tool-status.ready{color:#9ae0bd}.tool-status.unavailable{color:#f3b1a8}.tool-card p,.tool-card small{font-size:11px;color:#91adbb;line-height:1.7}.tool-entry,.links a{display:block;margin-top:10px;color:#79c4e8;text-decoration:none;font-size:12px}.workspace{display:grid;grid-template-columns:1fr 1fr;gap:16px}.panel{padding:24px}.eyebrow{font-size:11px;color:#6eb9de;letter-spacing:.08em}h2{font-size:19px;margin:8px 0 14px}.authoring>p:not(.eyebrow){font-size:13px;color:#a5bdc9;line-height:1.9}.boundary{color:#d1b58c!important;font-size:11px!important;line-height:1.8;border-top:1px dashed #345264;padding-top:14px;margin-top:20px}.links{display:flex;flex-wrap:wrap;gap:20px}.candidate-panel{margin-top:18px;display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:24px}.candidate-preview{min-height:400px;height:100%}.registration dl{display:grid;grid-template-columns:68px minmax(0,1fr);gap:10px;font-size:11px;color:#91adbb}.registration dd{margin:0;color:#c0d3de}.hash{overflow-wrap:anywhere;font-size:10px}fieldset{border:0;padding:0;margin:16px 0;display:grid;gap:12px}label{display:grid;gap:7px;color:#a4bdca;font-size:12px}input{min-width:0;background:#172f3e;color:#e9f0f4;border:1px solid #39586a;border-radius:6px;padding:9px;font:inherit}footer{padding-top:20px;font-size:12px;color:#9eb8c6;line-height:1.8}footer p[role=alert]{color:#ffcec0}.empty{font-size:12px;color:#91adbb}@media(max-width:1000px){.tools{grid-template-columns:repeat(2,minmax(0,1fr))}.candidate-panel{grid-template-columns:1fr 300px}.top{flex-wrap:wrap}}@media(max-width:720px){.workspace,.candidate-panel{grid-template-columns:1fr}.top nav{width:100%;order:3}.panel{padding:18px}.candidate-preview{height:300px;min-height:300px}.tools{grid-template-columns:1fr 1fr}.tool-card{padding:12px}.tool-card>div{flex-wrap:wrap}}
</style>
<style scoped>
.tool-card,.panel,.registration,.top h1{min-width:0}.tool-card>div{flex-wrap:wrap}.tool-card small,.tool-card p,.registration p,footer{overflow-wrap:anywhere}.model-entries{display:flex;gap:8px;flex-wrap:wrap}.unresolved{width:min(1440px,100%);margin:18px auto 0;box-sizing:border-box}.unresolved p{font-size:12px;line-height:1.8;overflow-wrap:anywhere}.unresolved textarea{display:block;box-sizing:border-box;width:100%;min-height:130px;margin:12px 0;background:#091b27;border:1px solid #39586a;border-radius:6px;color:#aac2d1;padding:10px;font-size:11px;resize:vertical}.exit-scrim{position:fixed;inset:0;z-index:90;background:#06111acc;display:grid;place-items:center;padding:16px}.exit-scrim>.panel{width:480px;max-width:100%}.exit-scrim p{font-size:12px;line-height:1.8}.exit-scrim button{margin:5px 8px 0 0}.top nav{flex-wrap:wrap}@media(max-width:640px){.tool-studio{padding:14px 12px}.top{gap:12px}.top h1{font-size:18px}.top>button{margin-left:0}.top nav{gap:12px}.tools{grid-template-columns:1fr}.model-entries button{flex:1 1 130px}.links{gap:10px 18px}.candidate-preview{min-height:250px;height:250px}.registration dl{grid-template-columns:64px minmax(0,1fr)}}
</style>
