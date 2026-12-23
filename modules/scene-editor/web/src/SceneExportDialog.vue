<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import type { AuthoringOperation } from './authoringWriteState'
import { listComposerVersions, type ComposerVersionSummary } from './sceneDocumentApi'
import { downloadExportBundle, exportJobSession as jobs, validateExport,
  type ExportReference, type ExportValidation } from './exportClient'

const props = defineProps<{ scenarioId: string; versionId?: string; dirty?: boolean }>()
const emit = defineEmits<{ close: []; 'operation-state': [AuthoringOperation] }>()
const versions = shallowRef<ComposerVersionSummary[]>([]), selected = ref(props.versionId ?? ''), loading = ref(false)
const contextScenario = ref(props.scenarioId), sourceChanged = ref(false), sourceMismatch = computed(() => sourceChanged.value || contextScenario.value !== props.scenarioId)
const localBusy = ref(false), error = ref(''), validation = shallowRef<ExportValidation | null>(null), downloaded = ref(false), exitConfirm = ref(false)
const controller = new AbortController(); let closed = false, generation = 0, timer: ReturnType<typeof setTimeout> | undefined, downloadUrl = ''
const host = ref<HTMLElement>(), previousFocus = typeof document !== 'undefined' && typeof HTMLElement !== 'undefined' && document.activeElement instanceof HTMLElement ? document.activeElement : null
const blocked = computed(() => jobs.blocked()), pending = computed(() => ['pending', 'checking'].includes(jobs.state.phase))
const busy = computed(() => localBusy.value || pending.value)
watch(() => [busy.value, jobs.state.phase], () => emit('operation-state', { pending: busy.value,
  unknown: ['unknown','checking','blocked'].includes(jobs.state.phase) }), { immediate: true })
const target = computed<ExportReference | null>(() => selected.value && versions.value.some(row => row.id === selected.value)
  ? { scenarioId: contextScenario.value, scenarioVersionId: selected.value } : null)
const validationMatches = computed(() => !!target.value && validation.value?.reference.scenarioId === target.value.scenarioId
  && validation.value.reference.scenarioVersionId === target.value.scenarioVersionId)
const passed = computed(() => validationMatches.value && validation.value?.structure.passed === true && validation.value.xsd.passed === true)
const job = computed(() => jobs.snapshot.value)
const jobMatches = computed(() => !!target.value && jobs.state.target?.reference.scenarioId === target.value.scenarioId
  && jobs.state.target.reference.scenarioVersionId === target.value.scenarioVersionId)
const statusLabels: Record<string, string> = { QUEUED: '已受理', RUNNING: '离线运行中', VALIDATING: '产物复验中', SUCCEEDED: '离线复验通过', FAILED: '离线作业失败', TIMED_OUT: '离线作业超时', CANCELLED: '离线作业已取消' }
function level(value?: { status: string; passed: boolean | null }) { return value?.passed === true ? '通过' : value?.passed === false ? '失败' : value?.status === 'unavailable' ? '不可用' : '未执行' }
function clearTimer() { if (timer) clearTimeout(timer); timer = undefined }
function schedule() {
  clearTimer()
  if (!closed && jobs.state.phase === 'unknown' && jobs.state.target?.jobId && !job.value?.finishedAt)
    timer = setTimeout(() => { timer = undefined; void refreshJob() }, 1000)
}
async function load() {
  if (closed || busy.value || sourceMismatch.value) return
  loading.value = true; error.value = ''; const current = ++generation
  try {
    const rows = await listComposerVersions(contextScenario.value, { signal: controller.signal })
    if (closed || current !== generation) return
    versions.value = rows
    if (!rows.some(row => row.id === selected.value)) selected.value = ''
  } catch (cause) { if (!closed) error.value = cause instanceof Error ? cause.message : '不可变版本目录读取失败' }
  finally { if (!closed && current === generation) loading.value = false }
}
function choose(value: Event) {
  if (closed || busy.value || blocked.value || sourceMismatch.value) return
  selected.value = (value.target as HTMLSelectElement).value; validation.value = null; downloaded.value = false; error.value = ''
}
async function check() {
  if (closed || busy.value || blocked.value || sourceMismatch.value || !target.value) return
  const reference = { ...target.value }, current = ++generation; localBusy.value = true; error.value = ''; downloaded.value = false
  try {
    const result = await validateExport(reference, controller.signal)
    if (!closed && current === generation) validation.value = result
  } catch (cause) { if (!closed && current === generation) { validation.value = null; error.value = cause instanceof Error ? cause.message : '标准校验失败' } }
  finally { if (!closed && current === generation) localBusy.value = false }
}
async function download() {
  if (closed || busy.value || blocked.value || sourceMismatch.value || !passed.value || !target.value || !validation.value) return
  localBusy.value = true; error.value = ''; const current = ++generation
  try {
    const result = await downloadExportBundle({ ...target.value }, validation.value.xoscSha256, controller.signal)
    if (closed || current !== generation) return
    if (downloadUrl) URL.revokeObjectURL(downloadUrl)
    downloadUrl = URL.createObjectURL(new Blob([result.bytes], { type: 'application/zip' }))
    const anchor = document.createElement('a'); anchor.href = downloadUrl; anchor.download = 'scene-export.zip'; anchor.click()
    URL.revokeObjectURL(downloadUrl); downloadUrl = ''; downloaded.value = true
  } catch (cause) { if (!closed) error.value = cause instanceof Error ? cause.message : '导出包下载或独立复核失败' }
  finally { if (!closed && current === generation) localBusy.value = false }
}
async function submit() {
  if (closed || busy.value || blocked.value || sourceMismatch.value || !passed.value || !target.value || !validation.value) return
  error.value = ''; clearTimer()
  try { await jobs.submit({ ...target.value }, validation.value.xoscSha256, controller.signal); if (!closed) schedule() }
  catch (cause) { if (!closed) error.value = cause instanceof Error ? cause.message : '离线作业受理未确认' }
}
async function refreshJob(cancel = false) {
  if (closed || busy.value || jobs.state.phase !== 'unknown' || !jobs.state.target?.jobId) return
  clearTimer(); error.value = ''
  try { await jobs.read(controller.signal, cancel); if (!closed) schedule() }
  catch (cause) { if (!closed) error.value = cause instanceof Error ? cause.message : '只读查询未确认，原编号及未知锁保留' }
}
function close() { if (closed || busy.value) return; if (blocked.value) { exitConfirm.value = true; return } emit('close') }
function retainAndClose() { if (!closed && !busy.value) emit('close') }
watch(() => [props.scenarioId, props.versionId], () => {
  if (busy.value || blocked.value) { sourceChanged.value = true; error.value = '场景身份已变化；原导出目标和未决作业保持冻结，不能套用旧版本目录或重新提交。请先核对原作业。'; return }
  generation++; validation.value = null; downloaded.value = false; sourceChanged.value = false
  contextScenario.value = props.scenarioId; selected.value = props.versionId ?? ''; versions.value = []; void load()
})
function keys(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(); return }
  if (event.key !== 'Tab' || !host.value) return
  const nodes = [...host.value.querySelectorAll<HTMLElement>('button,input,select,textarea,summary,[tabindex="0"]')]
    .filter(node => !node.matches(':disabled') && node.getClientRects().length)
  const first = nodes[0], last = nodes.at(-1)
  if (!first) { event.preventDefault(); return }
  if (event.shiftKey && (document.activeElement === first || document.activeElement === host.value)) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && (document.activeElement === last || document.activeElement === host.value)) { event.preventDefault(); first.focus() }
}
onMounted(() => { host.value?.focus(); void load(); schedule() })
onBeforeUnmount(() => { closed = true; generation++; clearTimer(); jobs.interrupt(); controller.abort(); if (downloadUrl) URL.revokeObjectURL(downloadUrl); if (previousFocus?.isConnected) previousFocus.focus() })
</script>
<template>
  <div class="export-scrim"><section ref="host" class="export-dialog" role="dialog" aria-modal="true" aria-labelledby="export-title" tabindex="-1" @keydown="keys">
    <header><div><h2 id="export-title">导出与离线验证</h2><p>选择主平台保存的不可变版本；当前画布内容不会直接提交给导出服务。</p></div><button aria-label="关闭导出窗口" :disabled="busy" @click="close">×</button></header>
    <div class="export-body">
      <p v-if="dirty" class="warning">当前有未保存编辑。导出只包含下面明确选择的历史版本，不包含这些编辑；需要新内容时先保存，再发布不可变版本。</p>
      <label class="version">不可变场景版本<select :value="selected" aria-label="导出不可变版本" :disabled="busy||blocked||loading||sourceMismatch" @change="choose"><option value="">请明确选择版本</option><option v-for="version in versions" :key="version.id" :value="version.id">{{ version.version }} · {{ version.createdAt }}</option></select><button :disabled="busy||blocked||loading||sourceMismatch" @click="load">{{ loading?'读取中…':'刷新版本' }}</button></label>
      <p v-if="!loading&&!versions.length" class="note">没有可用的不可变版本。请关闭此窗，保存草稿并发布为不可变版本。</p>
      <details class="identity"><summary>所选版本身份</summary><p>场景 {{ contextScenario }}<br/>版本 {{ selected||'尚未选择' }}</p></details>
      <div class="actions"><button :disabled="!target||busy||blocked||loading||sourceMismatch" @click="check">校验结构与XSD</button><button :disabled="!passed||busy||blocked||sourceMismatch" @click="download">下载并复核场景包</button><button class="primary" :disabled="!passed||busy||blocked||sourceMismatch" @click="submit">提交离线播放器验证</button></div>
      <p v-if="localBusy" class="note" role="status">正在核验所选版本，结果只属于本次目标…</p><p v-if="downloaded" class="success">已核验ZIP成员、CRC、原件SHA及精确版本清单，并发起附件下载。</p>
      <section class="levels" aria-label="验证层级"><div><b>结构</b><span>{{ level(validationMatches?validation?.structure:undefined) }}</span></div><div><b>完整XSD</b><span>{{ level(validationMatches?validation?.xsd:undefined) }}</span></div><div><b>离线播放器</b><span>{{ jobMatches&&job?statusLabels[job.status]:'未执行' }}</span></div><div><b>ScenarioRunner / CARLA</b><span>未执行，未验证原生效果</span></div></section>
      <p v-if="validationMatches&&validation" class="hash">XOSC SHA {{ validation.xoscSha256 }}</p>
      <section v-if="jobs.state.target" class="job"><h3>离线作业</h3><p class="note">目标 {{ jobs.state.target.reference.scenarioId }} / {{ jobs.state.target.reference.scenarioVersionId }}</p><p class="hash">作业 {{ jobs.state.target.jobId||'受理编号未收到' }}<br/>输入SHA {{ jobs.state.target.xoscSha256 }}</p>
        <p v-if="blocked" class="warning">{{ jobs.state.target.jobId?'仅查询原作业编号；取消请求不代表进程已结束或完成清理。':'离线提交结果未知且没有作业编号。禁止重新提交、换版或关闭后重开解除锁；现有接口不能按请求找回编号。' }}</p>
        <p v-if="job" class="note">{{ statusLabels[job.status] }} · {{ job.cancelRequested?'已请求取消':'尚未请求取消' }} · {{ job.cleanupConfirmed?'清理已确认':'清理未确认' }}</p><p class="note">{{ jobs.state.detail }}</p>
        <div class="actions"><button v-if="jobs.state.phase==='unknown'&&jobs.state.target.jobId" :disabled="busy" @click="refreshJob()">只读查询原作业</button><button v-if="jobs.state.phase==='unknown'&&jobs.state.target.jobId" :disabled="busy||jobs.state.target.cancelAttempted||!!job?.finishedAt" @click="refreshJob(true)">请求取消原作业</button></div>
        <details v-if="job?.result"><summary>离线产物复验详情</summary><pre>{{ JSON.stringify(job.result,null,2) }}</pre></details>
      </section>
      <p v-if="error" class="error" role="alert">{{ error }}</p><p class="note">离线结构、标准和播放器验证与原生运行分开判定；工具未配置、清理未确认及模型未接入均不能计为通过。</p>
      <div v-if="exitConfirm" class="exit"><p>退出窗口会保留本会话未决记录。再次打开仍只能核对原目标，不能重新提交。</p><button :disabled="busy" @click="exitConfirm=false">继续核对</button><button :disabled="busy" @click="retainAndClose">退出并保留未决记录</button></div>
    </div><footer><span>导出依据主平台精确版本；没有控制真实仿真世界。</span><button :disabled="busy" @click="close">关闭</button></footer>
  </section></div>
</template>
<style scoped>
.export-scrim{position:fixed;inset:0;z-index:85;background:#07111d99;display:flex;align-items:center;justify-content:center}.export-dialog{width:830px;max-width:calc(100vw - 32px);max-height:calc(100vh - 40px);background:#111f2bf5;border:1px solid #334b5c;border-radius:12px;display:flex;flex-direction:column;color:#e1edf5;font-family:"Microsoft YaHei",system-ui,sans-serif}header{display:flex;gap:15px;justify-content:space-between;padding:20px 24px 12px}h2{font-size:18px;margin:0}header p{font-size:12px;color:#9eb3c2;line-height:1.8;margin:7px 0 0}button,select{font:inherit;font-size:12px;border:0;border-radius:6px;background:#294556;color:#e4eff7;padding:8px 11px;min-width:0}button{cursor:pointer}button:disabled{opacity:.45;cursor:default}header>button{background:transparent;font-size:22px;padding:0 4px;align-self:flex-start}.primary{background:#287cb7}.export-body{overflow:auto;min-height:0;padding:0 24px 18px}.version{display:flex;gap:10px;align-items:center;font-size:12px;margin:12px 0}.version select{flex:1}.actions{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0}.levels{display:grid;grid-template-columns:1fr 1fr;border-top:1px dashed #35505f;border-bottom:1px dashed #35505f;padding:10px 0;gap:12px}.levels>div{display:flex;flex-direction:column;gap:7px;font-size:12px}.levels span{font-size:11px;color:#a5bdcd}.note,.identity{font-size:11px;color:#97afbe;line-height:1.9}.warning{font-size:12px;color:#e7ba82;line-height:1.9}.error{font-size:12px;color:#ffd1c7;background:#592c2988;padding:10px;line-height:1.9;overflow-wrap:anywhere}.success{color:#86d2a5;font-size:11px;line-height:1.8}.hash{font-family:ui-monospace;font-size:10px;overflow-wrap:anywhere;color:#90b2c6;line-height:1.9}.job{border-top:1px dashed #35505f;padding-top:14px;margin-top:14px}.job h3{font-size:13px;margin:0 0 8px}details{font-size:11px;color:#94b3c7}summary{cursor:pointer}pre{font-size:10px;max-height:250px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;background:#0b1722;padding:10px}.exit{padding:12px;background:#4b3226;border-radius:8px;font-size:12px;line-height:1.8}.exit button{margin-right:8px}footer{display:flex;align-items:center;gap:12px;padding:14px 24px;border-top:1px dashed #35505f}footer span{margin-right:auto;font-size:10px;color:#93acbd;line-height:1.8}@media(max-width:640px){header,.export-body{padding-left:16px;padding-right:16px}.version{flex-wrap:wrap}.version select{flex-basis:100%;order:1}.levels{grid-template-columns:1fr}footer{padding:12px 16px;flex-wrap:wrap}footer span{width:100%}}
</style>
