<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import type { ComposerRoadTransfer } from './sceneRoadTransfer'
defineProps<{ offer: ComposerRoadTransfer; busy?: boolean; error?: string }>()
const emit = defineEmits<{ close: []; confirm: [] }>(), host = ref<HTMLElement>()
const previousFocus = document.activeElement as HTMLElement | null
onMounted(() => host.value?.focus())
onBeforeUnmount(() => { if (previousFocus?.isConnected) previousFocus.focus() })
function keys(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); emit('close') }
  if (event.key !== 'Tab') return
  const buttons = [...host.value!.querySelectorAll<HTMLButtonElement>('button')].filter(button => !button.disabled)
  const first = buttons[0], last = buttons[buttons.length - 1]
  if (!first) { event.preventDefault(); return }
  if (event.shiftKey && (document.activeElement === first || document.activeElement === host.value)) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && (document.activeElement === last || document.activeElement === host.value)) { event.preventDefault(); first.focus() }
}
</script>
<template>
  <div class="transfer-scrim"><section ref="host" class="transfer-dialog" role="dialog" aria-modal="true" aria-labelledby="road-transfer-title" tabindex="-1" @keydown="keys">
    <h2 id="road-transfer-title">使用道路制作结果</h2><p>已从主平台独立读取道路原件，核对摘要和实际材料。确认后将道路绑定到当前场景；此操作可撤销。</p>
    <dl><dt>原件摘要</dt><dd>{{ offer.sha256 }}</dd><dt>道路</dt><dd>{{ offer.binding.preview.roads.length }} 条 · 实际路面 μ {{ offer.binding.road.roadMu }}</dd></dl>
    <p v-if="offer.hadRoad || offer.actorCount || offer.hadUnsavedChanges" class="warning">当前已有{{ offer.hadRoad?'道路、':'' }}{{ offer.actorCount }} 个对象{{ offer.hadUnsavedChanges?'及未保存修改':'' }}。只替换道路绑定，保留对象和其他编辑；请复核对象与新道路的位置关系。</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p><footer><span>仅编辑预览，未加载 CARLA</span><button @click="emit('close')">{{ busy?'取消核验':'取消' }}</button><button class="primary" :disabled="busy" @click="emit('confirm')">{{ busy?'再次读回核验中…':'确认绑定道路' }}</button></footer>
  </section></div>
</template>
<style scoped>
.transfer-scrim{position:fixed;inset:0;z-index:85;display:flex;align-items:center;justify-content:center;background:#07111d99}.transfer-dialog{width:520px;max-width:calc(100vw - 32px);max-height:calc(100vh - 48px);overflow:auto;box-sizing:border-box;border:1px solid #345366;border-radius:12px;background:#10212af5;color:#e5eff5;padding:24px;box-shadow:0 20px 75px #0005}h2{font-size:18px;margin:0 0 12px}p{font-size:12px;color:#9cb7c7;line-height:1.8}dl{font-size:11px;line-height:1.8}dt{color:#88a7b8}dd{margin:5px 0 12px;overflow-wrap:anywhere}.warning{color:#e1b17f}.error{color:#ffd0c5}footer{display:flex;align-items:center;gap:10px;margin-top:20px}footer span{margin-right:auto;color:#8ca8b7;font-size:10px}button{border:0;border-radius:6px;background:#274455;color:#ddecf5;padding:8px 11px;font:inherit;font-size:12px;cursor:pointer}.primary{background:#247bbb}button:disabled{opacity:.5;cursor:default}@media(max-width:600px){footer{flex-wrap:wrap}footer span{width:100%}}
</style>
