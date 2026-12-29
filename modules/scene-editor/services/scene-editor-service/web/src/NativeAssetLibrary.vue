<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { useRouter } from 'vue-router'
import { assetKindLabels, type ActorKind } from './assetTypes'
import { loadNativeAssets, type NativeAssetCatalog, type NativeAssetRef } from './nativeAssets'
import { nativeAssetEntryPath, nativeAssetLabel } from './nativeAssetEntry'
const props = defineProps<{ kind?: ActorKind | ''; query?: string; disabled?: boolean }>()
const router = useRouter(), catalog = shallowRef<NativeAssetCatalog>(), selected = shallowRef<NativeAssetRef>()
const busy = ref(false), error = ref('')
const rows = computed(() => catalog.value?.assets.filter(asset => (!props.kind || props.kind === asset.kind)
  && `${nativeAssetLabel(asset)} ${asset.name} ${asset.blueprintId}`.toLowerCase().includes((props.query ?? '').toLowerCase())) ?? [])
let controller: AbortController | undefined, generation = 0, closed = false
async function refresh() {
  if (props.disabled) return
  controller?.abort(); controller = new AbortController(); const owner = controller, current = ++generation
  catalog.value = undefined; selected.value = undefined; busy.value = true; error.value = ''
  try { const value = await loadNativeAssets(owner.signal); if (!closed && !owner.signal.aborted && current === generation) catalog.value = value }
  catch (cause) { if (!closed && !owner.signal.aborted && current === generation) error.value = cause instanceof Error ? cause.message : '原生目录读取失败' }
  finally { if (!closed && current === generation) busy.value = false }
}
function compose() {
  if (props.disabled || busy.value || !catalog.value || !selected.value || !rows.value.includes(selected.value)) return
  void router.push(nativeAssetEntryPath(catalog.value, selected.value))
}
function fixedLocation(asset: NativeAssetRef) {
  const point = catalog.value?.source.mapActors.find(row => row.nativeActorId === asset.nativeBinding?.nativeActorId)?.poseENU
  return point ? `固定位置（${point.x}, ${point.y}, ${point.z}）` : '固定位置待核对'
}
onMounted(refresh)
onBeforeUnmount(() => { closed = true; generation++; controller?.abort() })
</script>
<template>
  <section class="native-library" aria-label="当前CARLA原生资源库">
    <header><div><h2>当前 CARLA 原生资源</h2><p>原生引用不需要登记为 GLB；选择后进入编排，明确核对同源地图、角色和实际出生点。</p></div><button :disabled="disabled||busy" @click="refresh">{{ busy ? '读取原生目录…' : '重新读取原生目录' }}</button></header>
    <p v-if="catalog" :title="catalog.sourceSha256">{{ catalog.source.mapName }} · CARLA {{ catalog.source.serverVersion }} · {{ catalog.assets.length }} 个可选原生引用；原生几何预览与正式运行资格另行核验。</p>
    <p v-if="error" role="alert">{{ error }}。可重新读取，或在上方来源中明确切换到「已登记制作原件」；不会自动换来源。</p><p v-else-if="busy" role="status">正在读取真实引擎目录，不创建演示资产。</p>
    <p v-else-if="!rows.length">没有匹配的原生资源；请调整分类或检索条件。</p>
    <div v-else class="table-scroll"><table><thead><tr><th>资源名称</th><th>分类</th><th>原生来源</th><th>引用版本</th><th></th></tr></thead><tbody>
      <tr v-for="asset in rows" :key="asset.assetId" data-testid="native-library-row" :class="{selected:selected===asset}" :title="asset.blueprintId + ' · ' + asset.assetId + ' @ ' + asset.assetVersion" @click="!disabled&&(selected=asset)">
        <td>{{ nativeAssetLabel(asset) }}<small v-if="asset.sourceKind==='map-actor'">{{ fixedLocation(asset) }}</small></td><td>{{ assetKindLabels[asset.kind] }}</td><td>{{ asset.sourceKind === 'map-actor' ? '当前地图已有对象' : '当前引擎蓝图' }}</td><td>精确原生引用</td><td><button :disabled="disabled" @click.stop="selected=asset">{{ selected===asset?'已选择':'选择' }}</button></td>
      </tr></tbody></table></div>
    <footer v-if="selected&&rows.includes(selected)"><p :title="selected.assetId + ' · ' + selected.assetDigest">已选：{{ assetKindLabels[selected.kind] }} · {{ nativeAssetLabel(selected) }}。下一步仅进入制作文档，不生成对象、不切换真实世界。</p><button :disabled="disabled||busy" @click="compose">用此精确原生资产编排</button></footer>
  </section>
</template>
<style scoped>
.native-library{padding:18px 22px;color:#dbeafe;font-size:12px;line-height:1.8;min-height:0;overflow:auto}header,footer{display:flex;gap:18px;align-items:center;justify-content:space-between}h2{font-size:16px;margin:0}p{color:#9eb6c9;margin:8px 0}button{font:inherit;color:#dbeafe;background:#254151;border:1px solid #426078;border-radius:5px;padding:7px 11px;cursor:pointer;white-space:nowrap}button:disabled{opacity:.45;cursor:default}.table-scroll{overflow:auto;max-height:calc(100dvh - 360px);margin:14px 0}table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:10px 12px;border-bottom:1px solid #294253}th{color:#8fb1c9;font-weight:500}.selected,tbody tr:hover{background:#1d3b50}tbody tr{cursor:pointer}[role=alert]{color:#ffb4a6}footer{border-top:1px solid #426078;padding-top:12px}@media(max-width:700px){header,footer{display:block}.table-scroll{max-height:55dvh}}
</style>
