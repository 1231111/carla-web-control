<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AssetPreview from './AssetPreview.vue'
import { AssetFailure, getAssetVersion, loadAssetBytes, loadProductionBundle, submitAssetQualityReview, type ActorAssetRecord } from './assetTypes'
import { matchesQualitySubmission, qualityLabels, validateQualityChecks, verifyQualityDigest, type QualityChecks, type QualityKey, type QualitySubmission } from './assetQuality'
import { authoringWriteState, beginAuthoringCheck, beginAuthoringWrite, finishAuthoringCheck, finishAuthoringWrite, interruptAuthoringWrite, operationState, writeBlocked, type AuthoringOperation } from './authoringWriteState'

const props = defineProps<{ asset: ActorAssetRecord }>()
const emit = defineEmits<{ close: []; saved: [ActorAssetRecord]; 'operation-state': [AuthoringOperation] }>()
const state = authoringWriteState<QualitySubmission>(`asset-quality:${props.asset.assetId}@${props.asset.version}`)
const checks = ref<Partial<QualityChecks>>({}), decision = ref<'approved' | 'rejected'>('approved'), reference = ref(''), acknowledged = ref(false)
const busy = ref(false), error = ref(''), exitWarning = ref(false), host = ref<HTMLElement>()
const controller = new AbortController(), previousFocus = typeof document !== 'undefined' && document.activeElement instanceof HTMLElement ? document.activeElement : null
let closed = false
const locked = computed(() => writeBlocked(state)), unknown = computed(() => ['unknown', 'checking'].includes(state.phase))
const existing = computed(() => props.asset.qualityReview)
watch(() => [state.phase, busy.value], () => emit('operation-state', { ...operationState(state), pending: busy.value || operationState(state).pending }), { immediate: true })
async function originals(row: ActorAssetRecord) {
  await loadAssetBytes(row, controller.signal)
  if (row.productionBundle) await loadProductionBundle(row, controller.signal)
}
async function save() {
  if (busy.value || locked.value || existing.value) return
  error.value = ''
  let generation: number | undefined
  busy.value = true
  try {
    if (!acknowledged.value || !reference.value.trim()) throw new Error('请逐项人工核对并填写可复核的审核依据')
    const validated = validateQualityChecks(checks.value, props.asset.kind, decision.value)
    if (!props.asset.qualityContextSha256) throw new Error('服务端未提供审核上下文，请先升级并重新读取服务')
    const target: QualitySubmission = { expectedLatestVersion: Math.max(...(props.asset.versionNumbers ?? [props.asset.version])), expectedContextSha256: props.asset.qualityContextSha256, decision: decision.value, checks: validated, reference: reference.value.trim() }
    await originals(props.asset)
    if (closed || controller.signal.aborted) return
    generation = beginAuthoringWrite(state, target)
    const row = await submitAssetQualityReview(props.asset, target, controller.signal)
    if (finishAuthoringWrite(state, generation, 'confirmed') && !closed) emit('saved', row)
  } catch (cause) {
    const message = cause instanceof Error ? cause.message : '审核结果未确认'
    if (generation !== undefined) finishAuthoringWrite(state, generation, cause instanceof AssetFailure && !cause.outcomeUnknown ? 'rejected' : 'unknown', message)
    if (!controller.signal.aborted) error.value = message
  } finally { busy.value = false }
}
async function reconcile() {
  if (state.phase !== 'unknown' || busy.value) return
  const target = state.target!, generation = beginAuthoringCheck(state)
  busy.value = true; error.value = ''
  try {
    const row = await getAssetVersion(props.asset.assetId, props.asset.version, controller.signal)
    if (!row.qualityReview || row.qualityContextSha256 !== target.expectedContextSha256 || !matchesQualitySubmission(row.qualityReview, target)) throw new Error('精确版本审核尚未与原提交目标一致，未知锁保留')
    await verifyQualityDigest(row.qualityReview); await originals(row)
    if (closed || controller.signal.aborted) return
    if (finishAuthoringCheck(state, generation, true, '精确版本审核和原件已独立读回')) emit('saved', row)
  } catch (cause) { finishAuthoringCheck(state, generation, false, cause instanceof Error ? cause.message : '只读核对未完成') }
  finally { busy.value = false }
}
function close() { if (busy.value) return; if (unknown.value) exitWarning.value = true; else emit('close') }
function keys(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); close(); return }
  if (event.key !== 'Tab') return
  const nodes = [...host.value!.querySelectorAll<HTMLElement>('button,input,select,textarea,[tabindex="0"]')].filter(n => !n.matches(':disabled') && n.getClientRects().length)
  const first = nodes[0], last = nodes.at(-1)
  if (!first) { event.preventDefault(); return }
  if (event.shiftKey && (document.activeElement === first || document.activeElement === host.value)) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && (document.activeElement === last || document.activeElement === host.value)) { event.preventDefault(); first.focus() }
}
onMounted(() => host.value?.focus())
onBeforeUnmount(() => { closed = true; interruptAuthoringWrite(state); controller.abort(); if (previousFocus?.isConnected) previousFocus.focus() })
</script>

<template>
  <div class="review-scrim"><section ref="host" tabindex="-1" class="review-dialog" role="dialog" aria-modal="true" aria-labelledby="quality-title" @keydown="keys">
    <header><div><h2 id="quality-title">人工质量审核 · 第 {{ asset.version }} 版</h2><p>{{ asset.name }} · {{ asset.assetId }}</p></div><button @click="close" :disabled="busy" aria-label="关闭人工质量审核">×</button></header>
    <div class="body"><AssetPreview :asset="asset" class="preview"/>
      <p class="hint">请结合原始工程、模型预览和制作包逐项检查。Blender 自动检查不代替人工质量审核；此审核不会创建 CARLA 蓝图，也不证明碰撞或物理已生效。</p>
      <p class="hash">版本上下文摘要：{{ asset.qualityContextSha256 || '服务尚未提供，不可审核' }}</p>
      <section v-if="existing" class="receipt"><b>{{ existing.decision==='approved'?'本版人工审核已批准':'本版人工审核已拒绝' }}</b><p>审核人：{{ existing.reviewer }} · {{ existing.reviewedAt }}</p><p>{{ existing.reference }}</p><dl><template v-for="(label,key) in qualityLabels" :key="key"><dt>{{ label }}</dt><dd>{{ existing.checks[key]==='passed'?'通过':existing.checks[key]==='failed'?'未通过':'不适用' }}</dd></template></dl><p class="hash">回执摘要：{{ existing.sha256 }}</p><p>每版审核不可覆盖。修改模型或重新审核须登记新版本。</p></section>
      <fieldset v-else :disabled="busy || locked"><label v-for="(label,key) in qualityLabels" :key="key" class="check-row"><span>{{ label }}</span><select :aria-label="label+'审核'" v-model="checks[key as QualityKey]"><option :value="undefined" disabled>请选择人工检查结果</option><option value="passed">已人工核对通过</option><option value="failed">未通过</option><option v-if="key==='rig' && asset.kind!=='pedestrian'" value="not-applicable">不适用（依据中说明）</option></select></label><label class="stack">审核结论<select v-model="decision" aria-label="审核结论"><option value="approved">批准本版本质量</option><option value="rejected">拒绝本版本质量</option></select></label><label class="stack">审核依据<textarea v-model="reference" maxlength="2000" placeholder="填写原始工程、检查记录、截图或授权记录的可复核位置；不适用项说明原因"/></label><label class="ack"><input type="checkbox" v-model="acknowledged"/>我已实际核对以上项目，理解这不是引擎接入或生产验收。</label></fieldset>
      <section v-if="unknown" class="pending"><b>审核写入结果未知</b><p>{{ state.detail }}</p><button @click="reconcile" :disabled="busy">只读核对原版本审核</button></section>
      <p v-if="state.phase==='blocked'" role="alert">{{ state.detail }}</p><p v-if="error" class="error" role="alert">{{ error }}</p>
      <section v-if="exitWarning" class="pending"><p>退出保留本会话未知锁，不代表审核成功或失败。</p><button @click="exitWarning=false">继续核对</button><button @click="emit('close')">确认退出并保留未决记录</button></section>
    </div><footer><span>提交前重新核验原件及制作包；审核者由平台记录。</span><button @click="close" :disabled="busy">关闭</button><button v-if="!existing" class="primary" @click="save" :disabled="busy || locked || !asset.placementReady || !asset.qualityContextSha256">{{ busy?'核验与提交中…':'提交人工审核并读回' }}</button></footer>
  </section></div>
</template>

<style scoped>
.review-scrim{position:fixed;inset:0;z-index:65;background:#07111da6;display:grid;place-items:center}.review-dialog{width:780px;max-width:calc(100vw - 32px);max-height:calc(100vh - 40px);display:flex;flex-direction:column;border-radius:14px;background:#10212af5;backdrop-filter:blur(18px);color:#dfedf5;box-shadow:0 20px 75px #0005}header,footer{display:flex;gap:12px;align-items:center;padding:16px 24px}header{justify-content:space-between}h2{font-size:18px;margin:0}header p,.hint,.receipt p,.pending p{font-size:12px;line-height:1.8;color:#9bb7c8}.body{padding:0 24px 18px;overflow:auto;min-height:0}.preview{height:260px;min-height:260px}button,input,select,textarea{font:inherit;color:inherit;background:#254151;border:0;border-radius:6px;padding:8px 10px;box-sizing:border-box}button{cursor:pointer;font-size:12px}button:disabled,fieldset:disabled{opacity:.5}button:disabled{cursor:default}.primary{background:#247bbb}fieldset{border:0;padding:0;margin:0}.check-row{display:grid;grid-template-columns:135px minmax(0,1fr);gap:16px;align-items:center;border-bottom:1px dashed #35505e;padding:12px 0;font-size:12px}.stack{display:flex;flex-direction:column;gap:8px;margin-top:14px;font-size:12px}textarea{width:100%;min-height:90px;resize:vertical}.ack{display:flex;gap:8px;align-items:flex-start;font-size:12px;line-height:1.8;margin:14px 0}.hash{font-size:10px;color:#8ca8b8;overflow-wrap:anywhere}.pending,.receipt{padding:14px 0;border-top:1px dashed #35505e;font-size:12px}.pending button{margin-right:8px}.receipt dl{display:grid;grid-template-columns:135px 1fr;gap:10px;font-size:12px}.receipt dd{margin:0}.error{font-size:12px;color:#ffd0c5}footer{border-top:1px dashed #35505e}footer span{font-size:10px;color:#8faab8;margin-right:auto;max-width:50%;line-height:1.7}@media(max-width:620px){header,footer{padding:14px 16px}.body{padding:0 16px 16px}.check-row{grid-template-columns:105px 1fr;gap:10px}.preview{height:200px;min-height:200px}footer{flex-wrap:wrap}footer span{max-width:none;width:100%}}
</style>
