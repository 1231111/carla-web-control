<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { listSavedRoads, loadSavedRoad, type SavedRoadSummary } from './sceneRoadBinding'
import { writeRoadDrag } from './roadDragTransfer'
import NativeMapChoice from './NativeMapChoice.vue'
import type { NativeAssetCatalog } from './nativeAssets'
const props = withDefaults(defineProps<{ inline?: boolean; disabled?: boolean }>(), { inline: false, disabled: false })
const emit = defineEmits<{ close: []; bind: [binding: Awaited<ReturnType<typeof loadSavedRoad>>]; native: [binding: { catalog: NativeAssetCatalog; roadMu: number }] }>()
const origin = ref('saved')
const router = useRouter()
const roads = shallowRef<SavedRoadSummary[]>([]), selected = shallowRef<Awaited<ReturnType<typeof loadSavedRoad>> | null>(null), selectedSha = ref(''), search = ref(''), loading = ref(false), reading = ref(false), error = ref(''), host = ref<HTMLElement>()
const filtered = computed(() => roads.value.filter(row => `${row.name} ${row.sha256}`.toLowerCase().includes(search.value.toLowerCase())))
const controller = new AbortController(); let detailController: AbortController | undefined, revision = 0, closed = false
watch(search, () => { detailController?.abort(); revision++; selected.value = null; selectedSha.value = ''; reading.value = false; loading.value = false; error.value = '' })
watch(origin, () => { detailController?.abort(); revision++; selected.value = null; selectedSha.value = ''; reading.value = false; loading.value = false; error.value = '' })
watch(() => props.disabled, disabled => {
  if (disabled) { detailController?.abort(); revision++; selected.value = null; selectedSha.value = ''; reading.value = false; loading.value = false }
})
function failure(e: unknown) { return e instanceof Error ? e.message : '道路原件读取失败，未绑定任何道路' }
async function refresh() {
  detailController?.abort(); const current = ++revision; selected.value = null; selectedSha.value = ''; loading.value = true; reading.value = false; error.value = ''
  try { const result = await listSavedRoads(controller.signal); if (!closed && current === revision) roads.value = result }
  catch (e) { if (!closed && current === revision) { roads.value = []; error.value = failure(e) } }
  finally { if (!closed && current === revision) loading.value = false }
}
async function choose(sha: string) {
  if (props.disabled || props.inline && (loading.value || reading.value)) return
  detailController?.abort(); detailController = new AbortController(); const signal = AbortSignal.any([controller.signal, detailController.signal]), current = ++revision
  selected.value = null; selectedSha.value = sha; reading.value = true; error.value = ''
  try {
    const binding = await loadSavedRoad(sha, signal)
    if (!closed && !signal.aborted && current === revision && !props.disabled) {
      selected.value = binding
      if (props.inline) emit('bind', binding)
    }
  }
  catch (e) { if (!closed && !signal.aborted && current === revision) error.value = failure(e) }
  finally { if (!closed && current === revision) reading.value = false }
}
function drag(event: DragEvent, sha: string) {
  if (!props.inline || props.disabled || loading.value || reading.value || !event.dataTransfer) { event.preventDefault(); return }
  try { writeRoadDrag(event.dataTransfer, sha) }
  catch (cause) { event.preventDefault(); error.value = failure(cause) }
}
function keydown(event: KeyboardEvent) {
  if (props.inline) return
  if (event.key === 'Escape') { event.preventDefault(); emit('close'); return }
  if (event.key !== 'Tab') return
  const nodes = [...host.value!.querySelectorAll<HTMLElement>('button,input,select,a[href]')].filter(node => !node.matches(':disabled') && node.getClientRects().length), first = nodes[0], last = nodes[nodes.length - 1]
  if (event.shiftKey && (document.activeElement === first || document.activeElement === host.value)) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && (document.activeElement === last || document.activeElement === host.value)) { event.preventDefault(); first?.focus() }
}
onMounted(() => { if (!props.inline) host.value?.focus(); void refresh() })
onBeforeUnmount(() => { closed = true; revision++; controller.abort(); detailController?.abort() })
</script>
<template>
  <div :class="inline?'road-inline':'road-scrim'"><section ref="host" class="road-dialog" :role="inline?'region':'dialog'" :aria-modal="inline?undefined:true" :aria-labelledby="inline?undefined:'road-picker-title'" :aria-label="inline?'已保存道路原件':undefined" :tabindex="inline?undefined:-1" @keydown="keydown"><header v-if="!inline"><div><h2 id="road-picker-title">选择已保存道路</h2><p>从主平台唯一原件库读取，复算哈希、几何与实际材料后绑定。</p></div><button @click="emit('close')" aria-label="关闭道路选择">×</button></header><label class="source-choice">道路来源<select :value="origin" @change="origin=($event.target as HTMLSelectElement).value" aria-label="道路来源" :disabled="disabled"><option value="saved">已保存 OpenDRIVE 原件</option><option value="native">当前 CARLA 原生地图</option></select></label><NativeMapChoice v-if="origin==='native'" :disabled="disabled" @bind="value=>emit('native',value)"/><template v-else><p v-if="inline" class="drag-note">拖入道路原件以绑定；位置沿用来源坐标。</p><div class="tools"><input v-model="search" aria-label="检索已保存道路" placeholder="道路名称或摘要" :disabled="disabled"/><button @click="refresh" :disabled="loading||disabled">{{ loading?'读取中…':'刷新列表' }}</button><a v-if="!inline" href="/roads" @click.prevent="router.push('/roads')">创建道路</a></div><div class="body"><p v-if="!loading&&!roads.length&&!error" class="empty">尚无已保存道路。请在道路制作中生成或导入并保存，回来刷新。</p><p v-else-if="!loading&&!filtered.length&&!error" class="empty">没有符合条件的道路。</p><div class="road-list"><button v-for="road in filtered" :key="road.sha256" class="road-row" :class="{active:selectedSha===road.sha256}" :disabled="disabled||inline&&(loading||reading)" :draggable="inline&&!disabled&&!loading&&!reading" :title="inline?`${road.name} · ${road.bytes.toLocaleString()} 字节 · SHA-256 ${road.sha256}`:undefined" :aria-label="inline?`${road.name}，${(road.bytes/1024).toFixed(1)} KiB，可拖拽绑定，SHA-256 ${road.sha256}`:undefined" @dragstart="drag($event,road.sha256)" @click="choose(road.sha256)"><span v-if="inline" class="drag-handle" aria-hidden="true"/><strong>{{ road.name }}</strong><span>{{ (road.bytes/1024).toFixed(1) }} KiB</span><small>{{ road.sha256.slice(0,12) }}…</small><em v-if="inline">OpenDRIVE · 可绑定</em></button></div><p v-if="reading" class="note" role="status">正在读取原件并核验材料；不会用默认摩擦系数代替缺失数据。</p><section v-if="selected&&!inline" class="verified"><b>原件已核验</b><dl><dt>完整摘要</dt><dd>{{ selected.road.source==='opendrive'?selected.road.fileSha256:'内置地图' }}</dd><dt>道路几何</dt><dd>{{ selected.preview.roads.length }} 条道路</dd><dt>全局路面 μ</dt><dd>{{ selected.road.roadMu }}</dd><dt>材料分段</dt><dd>{{ selected.road.segments.length }} 段</dd></dl></section><p v-if="error" class="error" role="alert">{{ error }}</p></div><footer v-if="!inline"><span>绑定仅改变编排文档，未向真实引擎加载道路。</span><button @click="emit('close')">取消</button><button class="primary" @click="selected&&emit('bind',selected)" :disabled="disabled||!selected||reading||loading">绑定此道路</button></footer></template></section></div>
</template>
<style scoped>
.road-scrim{position:fixed;inset:0;z-index:70;background:#07111d88;display:flex;align-items:center;justify-content:center}.road-dialog{width:760px;max-width:calc(100vw - 32px);max-height:calc(100vh - 48px);background:#10212af5;backdrop-filter:blur(18px);border-radius:14px;color:#e1eef5;display:flex;flex-direction:column;box-shadow:0 20px 75px #0005}header{display:flex;justify-content:space-between;align-items:flex-start;padding:20px 24px 12px;gap:12px}h2{font-size:18px;margin:0}header p{font-size:12px;color:#91adbc;margin:8px 0 0}header>button{font-size:21px;background:transparent;padding:0 3px}button,input{font:inherit;font-size:12px;min-width:0;box-sizing:border-box;border:0;border-radius:6px;padding:8px 11px;background:#264253;color:#dfedf6}button{cursor:pointer}button:disabled{opacity:.45;cursor:default}.primary{background:#247bbb}.tools{display:flex;gap:10px;align-items:center;padding:2px 24px 14px}.tools input{margin-right:auto;flex:1;background:#1b3342;border:1px solid #3b5666}.tools a{color:#89c0df;font-size:12px;white-space:nowrap}.body{overflow:auto;min-height:0;padding:0 24px 16px}.road-row{width:100%;display:grid;grid-template-columns:1fr auto;gap:5px 10px;text-align:left;background:transparent;border-bottom:1px dashed #34505e;border-radius:0;padding:13px 10px}.road-row.active,.road-row:hover{background:#23465a}.road-row strong{font-size:13px;font-weight:500}.road-row span{color:#8daab9;font-size:11px}.road-row small{grid-column:1/-1;font-size:10px;color:#7e9eb0;overflow-wrap:anywhere}.empty{font-size:12px;line-height:1.8;text-align:center;color:#8eaab9;padding:25px 8px}.note{font-size:11px;color:#91adbc;line-height:1.8}.verified{margin-top:16px;padding-top:14px;border-top:1px dashed #35505e;font-size:12px}.verified>b{color:#82c4a4}.verified dl{display:grid;grid-template-columns:95px minmax(0,1fr);gap:8px;font-size:11px;line-height:1.8}.verified dt{color:#89a6b7}.verified dd{margin:0;overflow-wrap:anywhere}.error{font-size:12px;line-height:1.8;color:#ffd0c5;padding:10px;border-radius:6px;background:#552c2988}footer{display:flex;align-items:center;gap:10px;padding:14px 24px 18px;border-top:1px dashed #35505e}footer span{margin-right:auto;font-size:10px;line-height:1.7;color:#8da8b7;max-width:50%}@media(max-width:680px){header,.tools,.body{padding-left:16px;padding-right:16px}.tools{flex-wrap:wrap}.tools input{width:100%}footer{padding:12px 16px;flex-wrap:wrap}footer span{width:100%;max-width:none}}
.road-inline .road-dialog{width:auto;max-width:none;max-height:none;min-width:0;background:none;backdrop-filter:none;border-radius:0;box-shadow:none}.road-inline .tools{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px;padding:0 0 6px}.road-inline .tools input{width:100%;font-size:11px;padding:7px}.road-inline .tools button{font-size:10px;padding:6px}.road-inline .body{padding:0;max-height:240px}.road-inline .road-row{position:relative;grid-template-columns:minmax(0,1fr) auto;grid-template-rows:17px 14px;padding:7px 5px 7px 19px;gap:2px 7px;border-bottom:1px solid #263447}.road-inline .road-row[draggable="true"]{cursor:grab}.road-inline .road-row[draggable="true"]:active{cursor:grabbing}.road-inline .road-row strong{min-width:0;font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.road-inline .road-row>span:not(.drag-handle){font-size:9px;color:#94a3b8}.road-inline .road-row small{grid-column:1;font:9px/1.4 ui-monospace,Consolas,monospace;color:#788da3;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.road-inline .road-row em{grid-column:2;grid-row:2;justify-self:end;font-size:9px;color:#70c89a;font-style:normal}.road-inline .drag-handle{position:absolute;left:5px;top:50%;width:8px;height:14px;transform:translateY(-50%);opacity:.38;background:radial-gradient(circle,#94a3b8 1px,transparent 1.5px) 0 0/5px 5px,radial-gradient(circle,#94a3b8 1px,transparent 1.5px) 3px 0/5px 5px}.road-inline .road-row:hover .drag-handle{opacity:.9}.road-inline .road-row:focus-visible{outline:2px solid #3b82f6;outline-offset:-2px}.road-inline .road-row:hover{background:#162334}.road-inline .empty{font-size:11px;padding:12px 0}.road-inline .drag-note{font-size:10px;line-height:1.5;color:#94a3b8;margin:0 0 7px}.road-inline .error{margin:8px 0 0}
</style>

<style scoped>.source-choice{display:flex;gap:8px;align-items:center;padding:8px 24px;color:#cbd5e1;font-size:12px}.source-choice select{min-width:0;max-width:100%;background:#1e293b;color:#e2e8f0;border:1px solid #475569;padding:7px}.road-inline .source-choice{padding:4px 0;flex-direction:column;align-items:stretch}</style>
