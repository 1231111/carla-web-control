<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { assetKindLabels } from './assetTypes'
import type { ActorRole } from './sceneDocument'
import { loadNativeAssets, type NativeAssetCatalog, type NativeAssetRef } from './nativeAssets'
import { nativeAssetLabel, resolveNativeAssetEntry, type NativeAssetEntry } from './nativeAssetEntry'
const props = defineProps<{ target: NativeAssetEntry; boundSourceSha256?: string; boundMapName?: string; disabled?: boolean }>()
const emit = defineEmits<{ close: []; bind: [value: { catalog: NativeAssetCatalog; roadMu: number }]; choose: [value: { catalog: NativeAssetCatalog; asset: NativeAssetRef; role: ActorRole; spawnIndex: number }] }>()
const catalog = shallowRef<NativeAssetCatalog>(), asset = shallowRef<NativeAssetRef>(), error = ref(''), busy = ref(false)
const roadMu = ref<number | string>(''), role = ref<ActorRole | ''>(''), spawn = ref(-1)
const bound = computed(() => !!catalog.value && props.boundSourceSha256 === catalog.value.sourceSha256 && props.boundMapName === catalog.value.source.mapName)
const roles = computed<ActorRole[]>(() => asset.value?.kind === 'vehicle' ? ['ego','traffic'] : ['pedestrian','cyclist'].includes(asset.value?.kind ?? '') ? ['traffic'] : ['static'])
const canChoose = computed(() => bound.value && !!asset.value && roles.value.includes(role.value as ActorRole)
  && (asset.value.sourceKind === 'map-actor' || catalog.value!.source.spawnPoints.some(row => row.index === spawn.value)))
let controller: AbortController | undefined, generation = 0, closed = false
async function read() {
  controller?.abort(); controller = new AbortController(); const owner = controller, current = ++generation, target = props.target
  catalog.value = undefined; asset.value = undefined; role.value = ''; spawn.value = -1; roadMu.value = ''; error.value = ''; busy.value = true
  try {
    const value = await loadNativeAssets(owner.signal), exact = resolveNativeAssetEntry(target, value)
    if (!closed && !owner.signal.aborted && current === generation) { catalog.value = value; asset.value = exact }
  } catch (cause) { if (!closed && !owner.signal.aborted && current === generation) error.value = cause instanceof Error ? cause.message : '交接目录读取失败' }
  finally { if (!closed && current === generation) busy.value = false }
}
function bind() {
  if (props.disabled || busy.value || !catalog.value) return
  if (typeof roadMu.value !== 'number' || !Number.isFinite(roadMu.value) || roadMu.value < .1 || roadMu.value > .9) { error.value = '请明确填写0.1至0.9的路面设计μ；原生材料未由此应用'; return }
  error.value = ''; emit('bind', { catalog: catalog.value, roadMu: roadMu.value })
}
function choose() {
  if (!props.disabled && !busy.value && canChoose.value && catalog.value && asset.value)
    emit('choose', { catalog: catalog.value, asset: asset.value, role: role.value as ActorRole, spawnIndex: spawn.value })
}
watch(() => props.target, read)
onMounted(read)
onBeforeUnmount(() => { closed = true; generation++; controller?.abort() })
</script>
<template>
  <section class="native-entry floating" aria-label="资产库精确原生交接">
    <header><h2>使用资产库所选原生资源</h2><button @click="emit('close')" :disabled="disabled" aria-label="关闭原生资产交接">关闭</button></header>
    <p v-if="busy" role="status">正在重新核验所选精确来源和资产…</p><p v-if="error" role="alert">{{ error }}</p>
    <template v-if="catalog&&asset"><p :title="asset.assetId+' · '+asset.assetDigest">{{ assetKindLabels[asset.kind] }} · {{ nativeAssetLabel(asset) }}</p>
      <p :title="catalog.sourceSha256">目标地图：{{ catalog.source.mapName }}。本入口不自动改动文档、生成引擎对象或切换真实世界。</p>
      <p v-if="bound">已明确绑定同一来源地图；请继续选择对象角色和位置。</p>
      <template v-else><label>第一步：路面设计μ<input v-model.number="roadMu" aria-label="交接地图设计μ" type="number" min="0.1" max="0.9" step="0.05" :disabled="disabled"/></label>
        <p>绑定将更新制作文档的道路及同源天气；μ为设计记录，原生材料未由此应用。</p><button @click="bind" :disabled="disabled">绑定所选资产的同源地图</button></template>
      <label>第二步：对象角色<select v-model="role" aria-label="交接对象角色" :disabled="disabled||!bound"><option value="">请明确选择角色</option><option v-for="item in roles" :key="item" :value="item">{{ {ego:'主车',traffic:'交通参与者',static:'静态对象'}[item] }}</option></select></label>
      <label v-if="asset.sourceKind==='blueprint'">实际地图出生点<select v-model.number="spawn" aria-label="交接实际出生点" :disabled="disabled||!bound"><option :value="-1">请明确选择实际出生点</option><option v-for="point in catalog.source.spawnPoints" :key="point.index" :value="point.index">出生点 {{ point.index }} · ({{ point.poseENU.x }}, {{ point.poseENU.y }}, {{ point.poseENU.z }})</option></select></label>
      <p v-else>此对象使用当前地图记录的固定原生位置；不会把原生灯重新生成或移动到其他位置。</p>
      <button @click="choose" :disabled="disabled||!canChoose">添加所选精确原生资产</button>
    </template>
    <button v-if="error&&!catalog" @click="read" :disabled="disabled||busy">重新只读核验交接</button>
  </section>
</template>
<style scoped>
.native-entry{position:absolute;z-index:65;top:110px;right:25px;width:360px;max-width:calc(100% - 50px);max-height:calc(100dvh - 150px);overflow:auto;padding:18px;box-sizing:border-box;background:#10212af5;border:1px solid #426078;border-radius:10px;color:#dbeafe;font-size:12px;line-height:1.8}header{display:flex;align-items:center;justify-content:space-between;gap:12px}h2{font-size:15px;margin:0}p{margin:10px 0;color:#a8c0d1}label{display:flex;flex-direction:column;gap:6px;margin:12px 0}input,select,button{font:inherit;color:inherit;background:#254151;border:1px solid #426078;border-radius:5px;padding:7px 9px;box-sizing:border-box;max-width:100%}button{cursor:pointer}button:disabled,input:disabled,select:disabled{opacity:.45;cursor:default}[role=alert]{color:#ffb4a6}
</style>
