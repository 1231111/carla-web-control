<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { loadNativeAssets, type NativeAssetCatalog } from './nativeAssets'
const props = defineProps<{ disabled?: boolean }>()
const emit = defineEmits<{ bind: [value: { catalog: NativeAssetCatalog; roadMu: number }] }>()
const catalog = shallowRef<NativeAssetCatalog | null>(null), busy = ref(false), error = ref(''), roadMu = ref<number | string>('')
let controller = new AbortController(), revision = 0, closed = false
async function refresh() {
  if (props.disabled) return
  controller.abort(); controller = new AbortController(); const signal = controller.signal, current = ++revision
  catalog.value = null; error.value = ''; busy.value = true
  try { const value = await loadNativeAssets(signal); if (!closed && !signal.aborted && current === revision) catalog.value = value }
  catch (cause) { if (!closed && !signal.aborted && current === revision) error.value = cause instanceof Error ? cause.message : '原生地图来源不可读' }
  finally { if (!closed && current === revision) busy.value = false }
}
function bind() {
  if (props.disabled || busy.value || !catalog.value) return
  if (typeof roadMu.value !== 'number' || !Number.isFinite(roadMu.value) || roadMu.value < .1 || roadMu.value > .9) { error.value = '请明确填写0.1至0.9的路面设计 μ；目录没有提供原生材料回读值'; return }
  emit('bind', { catalog: catalog.value, roadMu: roadMu.value })
}
onMounted(refresh)
onBeforeUnmount(() => { closed = true; revision++; controller.abort() })
</script>
<template>
  <section aria-label="当前CARLA原生地图">
    <p>引用当前真实地图；绑定后按同一来源读取真实路网预览，不生成替代道路或切换引擎地图。原生天气参数随此次绑定从同一来源精确带入。</p>
    <button type="button" :disabled="disabled||busy" @click="refresh">重新读取原生地图</button><p v-if="busy" role="status">正在读取当前 CARLA 地图…</p><p v-if="error" role="alert">{{ error }}</p>
    <template v-if="catalog"><p>{{ catalog.source.mapName }} · CARLA {{ catalog.source.serverVersion }} · 世界 {{ catalog.source.worldId }}</p><p>OpenDRIVE 摘要：{{ catalog.source.opendriveSha256 }}<small>目录来源：{{ catalog.sourceSha256 }}</small></p>
      <label>路面设计 μ（非原生回读）<input v-model.number="roadMu" aria-label="原生地图路面设计μ" type="number" min="0.1" max="0.9" step="0.05" :disabled="disabled||busy"/></label>
      <p>μ 仅为设计字段，原生地图材料系数未读回、未应用；运行使用 NATIVE_DEFAULTS，不将设计值当作已经生效的摩擦参数。</p><button type="button" :disabled="disabled||busy" @click="bind">绑定此原生地图</button>
    </template>
  </section>
</template>
<style scoped>section{padding:12px 24px;font-size:12px;color:#dbeafe;overflow:auto;min-height:0}p,small{overflow-wrap:anywhere;line-height:1.7}small{display:block;color:#94a3b8}label{display:flex;flex-direction:column;gap:6px;margin:12px 0}input,button{font:inherit;color:inherit;background:#1e293b;border:1px solid #475569;border-radius:4px;padding:8px;max-width:100%}[role=alert]{color:#fca5a5}button:disabled{opacity:.5}</style>
