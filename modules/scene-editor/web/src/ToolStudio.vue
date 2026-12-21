<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef } from 'vue'
import CandidatePreview from './CandidatePreview.vue'
import { candidateAsset, convertModel, readOpenTools, registerModel, UnconfirmedRegistration,
  type CandidateDetails, type ConversionKind, type ModelCandidate, type OpenTool } from './toolIntegration'

const tools = shallowRef<OpenTool[]>([]), candidate = shallowRef<ModelCandidate | null>(null), file = shallowRef<File | null>(null)
const kind = ref<ConversionKind>('obstacle'), loading = ref(false), converting = ref(false), registering = ref(false)
const error = ref(''), message = ref('正在核查已配置的开源工具…'), registrationLocked = ref(false), registeredId = ref('')
const details = reactive<CandidateDetails>({ assetId: '', name: '', blueprintId: '', licenseName: '', licenseReference: '', origin: '' })
const statusLabels = { ready: '已接入', 'not-configured': '未配置', unavailable: '不可用' }
const sources: Record<OpenTool['id'], string> = {
  roadgen: 'https://github.com/autowarefoundation/roadgen', blender: 'https://www.blender.org',
  scenariogeneration: 'https://github.com/pyoscx/scenariogeneration', esmini: 'https://github.com/esmini/esmini',
}
const blenderReady = computed(() => tools.value.find(tool => tool.id === 'blender')?.status === 'ready')
const busy = computed(() => converting.value || registering.value)
let statusController: AbortController | undefined, conversionController: AbortController | undefined, registrationController: AbortController | undefined
let generation = 0, closed = false

async function refreshTools() {
  statusController?.abort(); const controller = statusController = new AbortController(); loading.value = true
  try {
    const result = await readOpenTools(controller.signal)
    if (closed || controller.signal.aborted) return
    tools.value = result
    message.value = '状态来自本机已配置工具。道路生成和模型处理可以分别使用。'
  } catch (cause) {
    if (!closed && !controller.signal.aborted) { tools.value = []; error.value = cause instanceof Error ? cause.message : '工具服务未连接' }
  } finally { if (!controller.signal.aborted) loading.value = false }
}
function resetCandidate() {
  generation++; conversionController?.abort(); candidate.value = null; registrationLocked.value = false; registeredId.value = ''; error.value = ''
}
function chooseFile(event: Event) {
  const input = event.target as HTMLInputElement, selected = input.files?.[0]
  input.value = ''; resetCandidate(); file.value = selected || null
  message.value = selected ? `已选择原件 ${selected.name}，等待 Blender 处理` : '请选择 GLB 原件'
}
async function convert() {
  if (!file.value || busy.value) return
  resetCandidate(); const current = generation, controller = conversionController = new AbortController()
  converting.value = true; message.value = 'Blender 正在隔离进程中处理真实原件…'
  try {
    const result = await convertModel(file.value, kind.value, controller.signal)
    if (closed || current !== generation || controller.signal.aborted) return
    candidate.value = result; message.value = '模型处理完成，原件与导出物摘要已分别核对'
  } catch (cause) {
    if (!closed && current === generation && !controller.signal.aborted) { error.value = cause instanceof Error ? cause.message : 'Blender 处理失败'; message.value = '未生成可确认的候选产物' }
  } finally { if (current === generation) converting.value = false }
}
function stopWaiting() {
  generation++; conversionController?.abort(); converting.value = false
  message.value = '已停止等待。服务端任务会按自身时限收尾，再次处理可能暂时返回忙碌。'
}
function download(kind: 'model' | 'report') {
  if (!candidate.value) return
  const result = candidate.value
  const blob = kind === 'model' ? new Blob([result.bytes.slice().buffer as ArrayBuffer], { type: 'model/gltf-binary' })
    : new Blob([JSON.stringify({ inputFile: result.fileName, ...result.report }, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob), link = document.createElement('a')
  try { link.href = url; link.download = `Blender-${result.sha256.slice(0, 12)}.${kind === 'model' ? 'glb' : 'json'}`; link.click() }
  finally { URL.revokeObjectURL(url) }
}
async function register() {
  if (!candidate.value || busy.value || registrationLocked.value) return
  const current = candidate.value
  error.value = ''
  try { candidateAsset(current, details) } catch (cause) { error.value = cause instanceof Error ? cause.message : '请补全登记资料'; return }
  const controller = registrationController = new AbortController(); registering.value = true
  message.value = '正在向主平台上传、登记并独立读回，写入不会自动重试…'
  try {
    const result = await registerModel(current, { ...details }, controller.signal)
    if (closed || candidate.value !== current) return
    registeredId.value = result.assetId; registrationLocked.value = true
    message.value = '已登记至主平台，元数据和原件均读回一致。可从资产库添加到场景编排。'
  } catch (cause) {
    if (!closed && !controller.signal.aborted) {
      error.value = cause instanceof Error ? cause.message : '资产登记失败'
      registrationLocked.value = cause instanceof UnconfirmedRegistration
      message.value = registrationLocked.value ? '登记结果待核对，已锁定重复提交' : '登记未完成，候选产物仍可下载'
    }
  } finally { registering.value = false }
}
onMounted(() => void refreshTools())
onBeforeUnmount(() => { closed = true; generation++; statusController?.abort(); conversionController?.abort(); registrationController?.abort() })
</script>

<template>
  <main class="tool-studio">
    <header class="top"><a href="/">〈 场景编辑</a><h1>开源制作工具</h1><nav><a href="/roads">道路制作</a><a href="/compose">场景编排</a><a href="/assets">资产库</a></nav><button :disabled="loading" @click="refreshTools">{{ loading ? '正在核查' : '刷新工具状态' }}</button></header>
    <section class="tools" aria-label="开源工具状态"><article v-for="tool in tools" :key="tool.id" class="tool-card"><div><a :href="sources[tool.id]" target="_blank" rel="noreferrer">{{ tool.name }}</a><span :class="['tool-status', tool.status]">{{ statusLabels[tool.status] }}</span></div><p>{{ tool.version || '版本未确认' }} · {{ tool.license }}</p><small>{{ tool.detail }}</small><a v-if="tool.id === 'roadgen'" class="tool-entry" href="/roads">进入道路生成与几何编辑 →</a></article><p v-if="!tools.length && !loading" class="empty">工具服务尚未返回可核验状态</p></section>
    <section class="workspace">
      <aside class="input-panel panel"><h2>Blender 模型处理</h2><p class="muted">上传真实 GLB，经无头 Blender 检查并导出浏览器候选。动态模型需具备相应分件或骨架。</p><label>模型种类<select v-model="kind" :disabled="busy" @change="resetCandidate"><option value="obstacle">静态障碍物</option><option value="vehicle">车辆</option><option value="pedestrian">行人</option><option value="traffic-light">交通灯</option></select></label><label class="upload">选择 GLB 原件<input type="file" accept=".glb,model/gltf-binary" :disabled="busy" @change="chooseFile" /></label><p class="file-name">{{ file?.name || '未选择文件' }}</p><p class="muted">原件上限 16 MiB，产物上限 32 MiB。静态障碍物适用于普通静态道具；车辆、行人和交通灯按各自检查项处理。</p><button class="primary" :disabled="!file || busy || !blenderReady" @click="convert">{{ converting ? 'Blender 处理中…' : '用 Blender 处理' }}</button><button v-if="converting" @click="stopWaiting">停止等待</button><p v-if="!blenderReady" class="warning">Blender 尚未就绪，请配置服务端工具路径后刷新状态。</p><template v-if="candidate"><h3>真实处理结果</h3><dl><dt>Blender</dt><dd>{{ candidate.report.blender }}</dd><dt>网格</dt><dd>{{ candidate.report.meshCount }} 个</dd><dt>几何尺寸（米）</dt><dd>{{ candidate.report.dimensions.lengthM }} × {{ candidate.report.dimensions.widthM }} × {{ candidate.report.dimensions.heightM }}</dd><dt>原件摘要</dt><dd class="hash">{{ candidate.sourceSha256 }}</dd><dt>产物摘要</dt><dd class="hash">{{ candidate.sha256 }}</dd></dl><div class="downloads"><button @click="download('model')">下载 GLB</button><button @click="download('report')">下载处理报告</button></div></template></aside>
      <CandidatePreview :candidate="candidate" />
      <aside class="register-panel panel"><h2>登记到主平台</h2><p class="muted">许可和来源由提交者核实。登记仅增加可追溯资产，CARLA 蓝图和物理能力仍需单独核验。主平台原件限 16 MiB，超过时先下载并减面或压缩。</p><fieldset :disabled="busy || !!registeredId"><label>中文名称<input v-model="details.name" maxlength="128" placeholder="例如 城市路口交通灯" /></label><label>资产编号<input v-model="details.assetId" maxlength="128" placeholder="唯一资产编号" /></label><label>目标蓝图标识<input v-model="details.blueprintId" maxlength="128" placeholder="待引擎核验的蓝图标识" /></label><label>原件来源<input v-model="details.origin" placeholder="来源网址或授权原件记录" /></label><label>许可证名称<input v-model="details.licenseName" placeholder="原件实际许可证" /></label><label>许可证来源<input v-model="details.licenseReference" placeholder="许可链接或已核验文件标识" /></label></fieldset><button class="primary" :disabled="!candidate || busy || registrationLocked" @click="register">{{ registering ? '正在登记并读回…' : registeredId ? '已登记并核对' : '登记到主平台' }}</button><a v-if="registeredId || registrationLocked" class="continue" href="/assets">进入资产库核对 →</a><p v-if="candidate?.kind === 'vehicle'" class="muted">轮胎宽度、侧偏刚度、弹簧刚度和悬架阻尼比以“未接入”登记，未生成物理参数。</p><p class="candidate-note">Blender 处理产物为候选模型，当前未进行 CARLA 导入及实物验证。</p></aside>
    </section>
    <footer><span role="status">{{ message }}</span><p v-if="error" role="alert">{{ error }}</p></footer>
  </main>
</template>

<style scoped>
.tool-studio{min-height:100dvh;box-sizing:border-box;background:#09131d;color:#e8f2f7;font-family:"Microsoft YaHei",system-ui,sans-serif;padding:24px clamp(16px,3vw,48px)}
.top{width:min(1440px,100%);min-height:58px;margin:0 auto 18px;display:flex;align-items:center;gap:18px;padding:0 4px}
.top h1{font-size:21px;font-weight:650;letter-spacing:.01em;margin:0;color:#f4f8fb}.top>a{color:#9bb5c3;text-decoration:none;font-size:13px}.top nav{display:flex;align-items:center;gap:6px;margin-left:12px}.top nav a{color:#b7cfdb;text-decoration:none;font-size:13px;padding:8px 12px;border-radius:7px}.top nav a:hover{background:#183244;color:#e9f5fb}.top>button{margin-left:auto}
button{background:#1a3546;color:#e9f2f6;border:1px solid #31566b;padding:9px 13px;border-radius:7px;cursor:pointer;font:inherit;font-size:12px}button:hover:not(:disabled){background:#24516a;border-color:#4785a3}button:disabled{opacity:.45;cursor:default}.primary{background:#1977a9;border-color:#3b9ccc;width:100%;margin:12px 0 4px}
.tools{width:min(1440px,100%);margin:0 auto 18px;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}.tool-card{min-height:118px;background:#102431;border:1px solid #29495b;border-radius:10px;padding:15px 16px;box-sizing:border-box}.tool-card>div{display:flex;align-items:center;justify-content:space-between;gap:10px}.tool-card>div>a{color:#d8edf6;font-size:14px;font-weight:600;text-decoration:none}.tool-status{border:1px solid #6f6042;color:#efd08b;background:#40391f;padding:3px 7px;font-size:10px;border-radius:5px;white-space:nowrap}.tool-status.ready{background:#123b31;color:#9ae0bd;border-color:#26735a}.tool-status.unavailable{background:#4d2928;color:#f3b1a8;border-color:#8d4742}.tool-card p{font-size:11px;color:#91adbb;margin:11px 0 6px}.tool-card small{display:block;min-height:32px;color:#819daa;font-size:11px;line-height:1.5}.tool-entry{display:inline-block;margin-top:7px;color:#79c4e8;text-decoration:none;font-size:11px}
.workspace{width:min(1440px,100%);margin:0 auto;display:grid;grid-template-columns:300px minmax(420px,1fr) 330px;gap:14px;align-items:stretch}.panel{background:#102431;border:1px solid #29495b;border-radius:10px;padding:18px;box-sizing:border-box}.input-panel,.register-panel{min-height:650px}.panel h2{font-size:16px;font-weight:600;margin:0 0 10px;color:#f0f6f9}.panel h3{font-size:13px;margin:20px 0 8px;color:#cde2eb}.muted{color:#8faab8;font-size:12px;line-height:1.65;margin:0 0 14px}.panel label{display:flex;flex-direction:column;gap:6px;color:#b5ccd7;font-size:12px;margin:14px 0}.panel input,.panel select{box-sizing:border-box;width:100%;background:#172f3e;border:1px solid #3a5b6d;color:#edf5f8;padding:9px;border-radius:6px;font:inherit}.panel .upload{padding:13px;border:1px dashed #477089;border-radius:7px;background:#0e202c}.upload input{padding:4px 0;border:0;font-size:11px;background:transparent}.file-name{font-size:11px;color:#9fb7c3;overflow-wrap:anywhere;min-height:17px}.warning{font-size:11px;color:#e8c685;line-height:1.6}dl{font-size:11px;line-height:1.7;margin:12px 0}dt{color:#7f9caa;margin-top:7px}dd{margin:0;color:#c9dde6}.hash{font-family:ui-monospace,monospace;font-size:10px;overflow-wrap:anywhere}.downloads{display:flex;gap:8px}.downloads button{flex:1;font-size:11px}fieldset{padding:0;border:0;margin:0}.continue{display:block;text-align:center;margin-top:15px;color:#83c7e7;text-decoration:none;font-size:12px}.candidate-note{color:#d9b978;font-size:11px;line-height:1.6;margin-top:18px}footer{width:min(1440px,100%);margin:14px auto 0;padding:11px 14px;background:#0f202b;border:1px solid #233f50;border-radius:8px;box-sizing:border-box;color:#a0bac7;font-size:12px;line-height:1.6}footer p{color:#ffc2b6;margin:5px 0 0}.empty{color:#a8bec9;font-size:13px}
@media(max-width:1120px){.tools{grid-template-columns:repeat(2,minmax(0,1fr))}.workspace{grid-template-columns:280px minmax(360px,1fr)}.register-panel{grid-column:1/-1;min-height:auto}.register-panel fieldset{display:grid;grid-template-columns:repeat(3,1fr);gap:0 16px}.top{flex-wrap:wrap}.top nav{margin-left:0}}@media(max-width:760px){.tool-studio{padding:14px}.top{gap:9px}.top h1{font-size:18px}.top nav{width:100%;order:3;overflow:auto}.top>button{margin-left:auto}.tools{grid-template-columns:1fr}.workspace{display:flex;flex-direction:column}.input-panel,.register-panel{min-height:auto}.workspace :deep(.candidate-preview){min-height:360px}.register-panel fieldset{grid-template-columns:1fr}}
</style>
