<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { assetKindLabels } from './assetTypes'
import type { ActorRole } from './sceneDocument'
import { loadNativeAssets, type NativeAssetCatalog, type NativeAssetRef } from './nativeAssets'
const props = defineProps<{ disabled?: boolean; role?: ActorRole }>()
const emit = defineEmits<{ choose: [value: { catalog: NativeAssetCatalog; asset: NativeAssetRef; role: ActorRole; spawnIndex: number }] }>()
const catalog = shallowRef<NativeAssetCatalog | null>(null), busy = ref(false), error = ref(''), query = ref(''), choice = ref(''), role = ref<ActorRole | ''>(props.role ?? ''), spawn = ref(-1)
const asset = computed(() => catalog.value?.assets.find(row => row.assetId === choice.value))
const choices = computed(() => catalog.value?.assets.filter(row => `${row.name} ${row.blueprintId}`.toLowerCase().includes(query.value.toLowerCase())) ?? [])
const roles = computed<ActorRole[]>(() => asset.value?.kind === 'vehicle' ? ['ego', 'traffic'] : ['pedestrian', 'cyclist'].includes(asset.value?.kind ?? '') ? ['traffic'] : ['static'])
const valid = computed(() => !!catalog.value && !!asset.value && roles.value.includes(role.value as ActorRole) && (asset.value.sourceKind === 'map-actor' || catalog.value!.source.spawnPoints.some(row => row.index === spawn.value)))
let controller = new AbortController(), generation = 0, closed = false
async function refresh() {
  if (props.disabled) return
  controller.abort(); controller = new AbortController(); const signal = controller.signal, current = ++generation
  catalog.value = null; choice.value = ''; spawn.value = -1; error.value = ''; busy.value = true
  try { const value = await loadNativeAssets(signal); if (!closed && !signal.aborted && current === generation) catalog.value = value }
  catch (cause) { if (!closed && !signal.aborted && current === generation) error.value = cause instanceof Error ? cause.message : '原生目录读取失败' }
  finally { if (!closed && current === generation) busy.value = false }
}
function choose() { if (!props.disabled && !busy.value && valid.value && catalog.value && asset.value) emit('choose', { catalog: catalog.value, asset: asset.value, role: role.value as ActorRole, spawnIndex: spawn.value }) }
onMounted(refresh)
onBeforeUnmount(() => { closed = true; generation++; controller.abort() })
</script>
<template>
  <section aria-label="当前CARLA原生资产">
    <p>原生位姿标记，无 GLB 模型预览。使用当前引擎提供的精确蓝图或地图对象，不创建替代车模；请先在道路选择中绑定同一原生地图。</p>
    <button type="button" :disabled="disabled || busy" @click="refresh">重新读取原生目录</button><p v-if="busy" role="status">正在读取当前 CARLA 原生来源…</p><p v-if="error" role="alert">{{ error }}</p>
    <template v-if="catalog"><p>{{ catalog.source.mapName }} · 世界 {{ catalog.source.worldId }}<small>来源 {{ catalog.sourceSha256 }}</small></p>
      <label>检索原生蓝图<input v-model="query" aria-label="检索原生蓝图" :disabled="disabled || busy" /></label>
      <label>原生资产<select v-model="choice" aria-label="选择原生资产" :disabled="disabled || busy"><option value="">请选择当前目录原件</option><option v-for="item in choices" :key="item.assetId" :value="item.assetId">{{ assetKindLabels[item.kind] }} · {{ item.name }} · {{ item.blueprintId }}{{ item.sourceKind === 'map-actor' ? ' · 地图已有对象' : '' }}</option></select></label>
      <template v-if="asset"><p>{{ asset.assetId }} @ {{ asset.assetVersion }}<small>{{ asset.assetDigest }}</small></p><label>原生对象角色<select v-model="role" aria-label="原生对象角色" :disabled="disabled || !!props.role"><option value="">请选择角色</option><option v-for="item in roles" :key="item" :value="item">{{ {ego:'主车',traffic:'交通参与者',static:'静态对象'}[item] }}</option></select></label>
        <label v-if="asset.sourceKind === 'blueprint'">实际地图出生点<select v-model.number="spawn" aria-label="原生地图出生点" :disabled="disabled"><option :value="-1">请选择实际出生点</option><option v-for="point in catalog.source.spawnPoints" :key="point.index" :value="point.index">{{ point.index }} · ({{ point.poseENU.x }}, {{ point.poseENU.y }}, {{ point.poseENU.z }}) · {{ point.poseENU.yawDeg }}°</option></select></label>
        <p v-else>引用同一世界的原生地图对象；原生灯的位置和身份仍须在正式预检回读。</p>
      </template>
      <button type="button" :disabled="disabled || busy || !valid" @click="choose">使用原生精确引用</button>
    </template>
  </section>
</template>
<style scoped>section{padding:12px 24px;color:#dbeafe;font-size:12px}p,small{overflow-wrap:anywhere;line-height:1.7}small{display:block;color:#94a3b8}label{display:flex;flex-direction:column;gap:5px;margin:10px 0}select,input,button{font:inherit;color:inherit;background:#1e293b;border:1px solid #475569;border-radius:4px;padding:8px;min-width:0;max-width:100%}button:disabled{opacity:.5}[role=alert]{color:#fca5a5}</style>
