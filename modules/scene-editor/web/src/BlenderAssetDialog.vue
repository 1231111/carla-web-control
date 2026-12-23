<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import AssetPreview from './AssetPreview.vue'
import { AssetFailure, assetKindLabels } from './assetTypes'
import { loadBlenderProfiles, processBlenderAsset, type BlenderCandidate, type BlenderProfile } from './blenderAssets'

const emit = defineEmits<{ close: []; register: [candidate: BlenderCandidate]; 'create-model': [kind: 'vehicle' | 'pedestrian' | 'traffic-light'] }>()
const props = defineProps<{ initialKind?: 'vehicle' | 'pedestrian' | 'traffic-light' }>()
const profiles = shallowRef<BlenderProfile[]>([]), selectedId = ref(''), input = ref<HTMLInputElement>(), source = shallowRef<File | null>(null)
const loading = ref(false), busy = ref(false), error = ref(''), status = ref('正在核验制作服务…')
const candidate = shallowRef<BlenderCandidate | null>(null), preview = shallowRef<Uint8Array | null>(null)
const selected = computed(() => profiles.value.find(p => p.id === selectedId.value))
const creationKind = computed(() => { const kind = selected.value?.kind ?? props.initialKind; return kind === 'pedestrian' || kind === 'traffic-light' ? kind : 'vehicle' })
const disabledReason = computed(() => loading.value ? '正在核验已有模型处理配置，请稍候。'
  : busy.value ? 'Blender 正在处理原件，请等待结果或取消。'
  : !selected.value ? '请先选择已部署的处理配置。'
  : !selected.value.available ? selected.value.reason || '当前处理配置不可用。'
  : !source.value ? '尚未选择原件：此入口处理已有模型，请选择与审核配置匹配的 GLB / FBX。要从零制作，请点击“自主建模”。' : '')
const dialogHost = ref<HTMLElement>(), previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
const urls = new Map<string, string>(); let revision = 0, closed = false, controller = new AbortController()
function message(e: unknown) { return e instanceof AssetFailure ? e.message : '制作响应读取或核验失败，未确认候选结果' }
function clearCandidate() { candidate.value = null; preview.value = null; for (const url of urls.values()) URL.revokeObjectURL(url); urls.clear() }
async function refresh() {
  controller.abort(); controller = new AbortController(); const current = ++revision
  loading.value = true; error.value = ''; profiles.value = []; selectedId.value = ''; source.value = null; clearCandidate()
  try { const rows = await loadBlenderProfiles(controller.signal); if (closed || current !== revision) return; profiles.value = rows; selectedId.value = rows.find(p => p.available && (props.initialKind ? p.kind === props.initialKind : true))?.id ?? ''; status.value = rows.some(p => p.available) ? '请选择已审核配置及其对应原件' : '制作服务未接入，所有配置当前不可用' }
  catch (e) { if (!closed && current === revision) { error.value = message(e); status.value = '制作服务未就绪' } }
  finally { if (!closed && current === revision) loading.value = false }
}
function changeProfile() { source.value = null; clearCandidate(); error.value = ''; status.value = '请选择与审核摘要一致的原件' }
function selectFile(event: Event) { const node = event.target as HTMLInputElement; source.value = node.files?.[0] ?? null; node.value = ''; clearCandidate(); error.value = ''; status.value = source.value ? '原件已选择，尚未开始制作' : '请选择原件' }
async function make() {
  if (disabledReason.value || !selected.value || !source.value) return
  const current = ++revision; busy.value = true; error.value = ''; clearCandidate(); status.value = '正在执行 Blender 分件、材质、碰撞检查与双格式导出…'
  try {
    const result = await processBlenderAsset(selected.value, source.value, controller.signal)
    if (closed || current !== revision) return
    const bytes = new Uint8Array(await result.file.arrayBuffer())
    if (closed || current !== revision) return
    candidate.value = result; preview.value = bytes; status.value = '制作与独立复读通过，候选包及四成员摘要已核验'
  } catch (e) { if (!closed && current === revision) { error.value = message(e); status.value = '未确认制作成功，没有登记资产' } }
  finally { if (!closed && current === revision) busy.value = false }
}
function download(role: 'package' | 'report') {
  if (!candidate.value) return
  const old = urls.get(role); if (old) URL.revokeObjectURL(old)
  const blob = role === 'package' ? new Blob([candidate.value.packageBytes], { type: 'application/zip' }) : new Blob([JSON.stringify(candidate.value.report, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob); urls.set(role, url); const link = document.createElement('a'); link.href = url; link.download = role === 'package' ? `${selectedId.value}-candidate.zip` : 'report.json'; link.click()
}
function keydown(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); emit('close'); return }
  if (event.key !== 'Tab') return
  const nodes = [...dialogHost.value!.querySelectorAll<HTMLElement>('button,input,select,a[href],[tabindex="0"]')].filter(n => !n.matches(':disabled') && n.getClientRects().length)
  const first = nodes[0], last = nodes[nodes.length - 1]
  if (!first) { event.preventDefault(); return }
  if (event.shiftKey && (document.activeElement === first || document.activeElement === dialogHost.value)) { event.preventDefault(); last.focus() }
  else if (!event.shiftKey && (document.activeElement === last || document.activeElement === dialogHost.value)) { event.preventDefault(); first.focus() }
}
onMounted(() => { dialogHost.value?.focus(); void refresh() })
onBeforeUnmount(() => { closed = true; revision++; controller.abort(); clearCandidate(); if (previousFocus?.isConnected) previousFocus.focus() })
</script>

<template>
  <div class="blender-scrim"><section ref="dialogHost" class="blender-dialog" role="dialog" aria-modal="true" aria-labelledby="blender-title" tabindex="-1" @keydown="keydown">
    <header><div><h2 id="blender-title">{{ initialKind ? '已有' + assetKindLabels[initialKind] + '模型处理' : '已有模型处理' }} · Blender</h2><p>对已有 GLB / FBX 原件执行分件、碰撞检查与双格式导出。从零制作模型请进入自主建模。</p></div><button class="close" @click="emit('close')" aria-label="关闭制作弹窗">×</button></header>
    <div class="body">
      <div class="controls"><label>制作配置<select v-model="selectedId" @change="changeProfile" :disabled="loading || busy"><option value="" disabled>选择已部署配置</option><option v-for="p in profiles" :key="p.id" :value="p.id" :disabled="!p.available">{{ p.name }}{{ p.available ? '' : '（未接入）' }}</option></select></label><button @click="refresh" :disabled="loading || busy">{{ loading ? '核验中…' : '重新核验' }}</button><button @click="input?.click()" :disabled="!selected?.available || busy">选择 GLB / FBX 原件</button><input ref="input" hidden type="file" accept=".glb,.fbx" @change="selectFile"/></div>
      <p class="source">{{ source?.name || '仅接受与审核配置摘要一致、非空且不超过 128 MiB 的原件。' }}</p>
      <p v-for="p in profiles.filter(row => !row.available)" :key="p.id" class="warning">{{ p.name }}：{{ p.reason }}</p>
      <dl v-if="selected?.available" class="profile"><dt>外部原件授权</dt><dd>{{ selected.license?.name }} · {{ selected.license?.reference }}</dd><dt>原件审核摘要</dt><dd class="hash">{{ selected.sourceSha256 }}</dd></dl>
      <p id="blender-start-state" class="state" role="status">{{ disabledReason || status }}</p><p v-if="error" class="error" role="alert">{{ error }}</p>
      <template v-if="candidate">
        <AssetPreview :bytes="preview" class="candidate-preview"/>
        <dl class="evidence"><dt>制作类型</dt><dd>{{ assetKindLabels[candidate.document.kind] }}</dd><dt>工具版本</dt><dd>Blender {{ candidate.report.blender }}</dd><dt>几何尺寸</dt><dd>{{ candidate.document.dimensions.lengthM }} × {{ candidate.document.dimensions.widthM }} × {{ candidate.document.dimensions.heightM }} 米</dd><dt>碰撞候选</dt><dd>已导出盒碰撞体，待引擎导入核验</dd><dt>包摘要</dt><dd class="hash">{{ candidate.packageSha256 }}</dd></dl>
        <div class="downloads"><button @click="download('package')">下载候选包</button><button @click="download('report')">下载制作报告</button><span>包含真实 GLB、FBX、清单与报告；登记后保留版本绑定。</span></div>
      </template>
      <p class="warning boundary">候选制作通过不代表 CARLA 蓝图已存在或物理效果已生效。下一步补充中文名称、资产编号和蓝图标识，再由主平台保存并独立读回。</p>
    </div>
    <footer><button :disabled="busy" @click="emit('create-model', creationKind)">自主建模</button><button @click="emit('close')">{{ busy ? '取消制作并关闭' : '关闭' }}</button><button v-if="!candidate" class="primary" @click="make" :disabled="!!disabledReason" :title="disabledReason" aria-describedby="blender-start-state">{{ busy ? '正在处理…' : '开始处理已有模型' }}</button><button v-else class="primary" @click="emit('register', candidate)">进入资产登记</button></footer>
  </section></div>
</template>

<style scoped>
.blender-scrim{position:fixed;inset:0;z-index:45;background:#07111da6;display:flex;align-items:center;justify-content:center}.blender-dialog{width:850px;max-width:calc(100vw - 32px);max-height:calc(100vh - 48px);display:flex;flex-direction:column;background:#101f2af5;color:#e0ebf1;border-radius:14px;box-shadow:0 18px 70px #0005;backdrop-filter:blur(18px)}header{display:flex;align-items:flex-start;justify-content:space-between;padding:20px 24px 12px;gap:15px}h2{font-size:18px;margin:0}header p{font-size:12px;color:#96afbd;margin:8px 0 0;line-height:1.7}.body{padding:0 24px 16px;overflow:auto;min-height:0}button,select{border:0;border-radius:6px;background:#263e4d;color:#dcecf5;padding:8px 12px;font:inherit;font-size:12px}button{cursor:pointer}button:disabled,select:disabled{opacity:.45;cursor:default}.close{background:transparent;font-size:21px;padding:0 3px}.primary{background:#2677b5}.controls{display:flex;gap:10px;align-items:flex-end;flex-wrap:wrap;margin-top:10px}.controls label{display:flex;flex-direction:column;gap:6px;font-size:11px;color:#a6c0cf}.controls select{min-width:200px}.source,.state{font-size:12px;color:#a9c4d3;line-height:1.8}.profile,.evidence{display:grid;grid-template-columns:95px minmax(0,1fr);gap:9px 12px;font-size:11px;line-height:1.7;padding:12px 0;border-top:1px dashed #385360}.profile dt,.evidence dt{color:#8faab8}.profile dd,.evidence dd{margin:0;overflow-wrap:anywhere}.hash{font-size:10px;overflow-wrap:anywhere}.candidate-preview{height:310px;min-height:310px}.downloads{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.downloads span{font-size:10px;color:#94acba}.warning{color:#e4b789;font-size:11px;line-height:1.8}.boundary{border-top:1px dashed #385360;padding-top:12px;margin-bottom:0}.error{color:#ffd0c6;background:#51292788;padding:10px;border-radius:7px;font-size:12px;line-height:1.8}footer{display:flex;justify-content:flex-end;gap:10px;padding:14px 24px 18px;border-top:1px dashed #385360}@media(max-width:680px){header,.body{padding-left:16px;padding-right:16px}.controls label{width:100%}.controls select{width:100%}.evidence,.profile{grid-template-columns:80px minmax(0,1fr)}.candidate-preview{height:260px;min-height:260px}}
</style>
<style scoped>
.controls label{min-width:0}.controls select{max-width:100%}.source{overflow-wrap:anywhere}h2{overflow-wrap:anywhere}@media(max-width:640px){.blender-dialog{max-height:calc(100dvh - 24px);max-width:calc(100vw - 24px)}.controls>button{flex:1 1 120px}footer{padding-left:16px;padding-right:16px;flex-wrap:wrap}footer button{flex:1 1 120px}}
</style>
