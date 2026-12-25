<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import type { SceneLeavePrompt } from './sceneLeaveGuard'
defineProps<{ prompt: SceneLeavePrompt; busy: boolean; unknown: boolean; canSave: boolean }>()
const emit = defineEmits<{ choose: [action: 'cancel' | 'discard' | 'save'] }>(), host = ref<HTMLElement>()
const previous = typeof document === 'undefined' ? null : document.activeElement
onMounted(() => host.value?.focus())
onBeforeUnmount(() => { if (typeof HTMLElement !== 'undefined' && previous instanceof HTMLElement && previous.isConnected) previous.focus() })
function keys(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); if (!document.activeElement?.closest('[aria-busy="true"]')) emit('choose', 'cancel') }
  if (event.key !== 'Tab') return
  const nodes = [...host.value!.querySelectorAll<HTMLButtonElement>('button')].filter(node => !node.disabled), first = nodes[0], last = nodes.at(-1)
  if (!first) { event.preventDefault(); return }
  if (event.shiftKey && (document.activeElement === first || document.activeElement === host.value)) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && (document.activeElement === last || document.activeElement === host.value)) { event.preventDefault(); first.focus() }
}
</script>
<template>
  <div class="leave-scrim"><section ref="host" class="leave-dialog" role="dialog" aria-modal="true" aria-labelledby="scene-leave-title" :aria-busy="prompt.saving" tabindex="-1" @keydown="keys">
    <h2 id="scene-leave-title">离开场景编辑</h2><p v-if="unknown">上次写入结果未知。当前内容保留，不能重复提交；请先在主平台核对场景与版本。</p><p v-else-if="busy">当前操作尚未确认，请等待完成，避免中断写入或丢失回执。</p><p v-else>当前有未保存修改。保存并独立读回成功后才会离开；放弃编辑不会修改主平台已保存版本。</p>
    <p v-if="prompt.error" class="error" role="alert">{{ prompt.error }}</p>
    <footer><button :disabled="prompt.saving" @click="emit('choose','cancel')">继续编辑</button><button :disabled="prompt.saving || busy || unknown" @click="emit('choose','discard')">放弃编辑并离开</button><button class="primary" :disabled="prompt.saving || busy || unknown || !canSave" @click="emit('choose','save')">{{ prompt.saving?'保存核验中…':'保存并离开' }}</button></footer>
  </section></div>
</template>
<style scoped>
.leave-scrim{position:fixed;inset:0;z-index:100;display:grid;place-items:center;background:#07111daa}.leave-dialog{box-sizing:border-box;width:500px;max-width:calc(100vw - 32px);max-height:calc(100vh - 48px);overflow:auto;padding:24px;border-radius:12px;background:#10212af5;color:#e5eff5;box-shadow:0 20px 75px #0005}h2{font-size:18px;margin:0 0 12px}p{font-size:12px;line-height:1.9;color:#a4bdca}.error{color:#ffd0c5}footer{display:flex;justify-content:flex-end;gap:10px;flex-wrap:wrap;margin-top:20px}button{font:inherit;font-size:12px;border:0;border-radius:6px;padding:8px 11px;background:#274455;color:#e3edf5;cursor:pointer}.primary{background:#247bbb}button:disabled{opacity:.45;cursor:default}
</style>
