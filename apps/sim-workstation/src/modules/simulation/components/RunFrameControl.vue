<script setup lang="ts">
import { onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { api } from '../api/index'
import { type RunTimelinePage } from '../contracts/index'
import { commands } from '../../cloud-control/models/fleet'
import { frameControl, type TimelineEntry } from '../models/runFrameControl'

const props = defineProps<{ runId: string; mode: RunTimelinePage['mode']; item: TimelineEntry }>()
const detail = shallowRef<ReturnType<typeof frameControl>>()
const error = ref('')
let request: AbortController | undefined
async function read() {
  request?.abort()
  const owner = request = new AbortController()
  const { runId, mode, item } = props
  detail.value = undefined
  error.value = ''
  try {
    const raw = await api.runFrame(runId, item.frame, owner.signal)
    if (!owner.signal.aborted) detail.value = frameControl(raw, runId, mode, item)
  } catch (e) {
    if (!owner.signal.aborted) error.value = e instanceof Error ? e.message : String(e)
  }
}
watch(() => [props.runId, props.mode, props.item], read, { immediate: true })
onBeforeUnmount(() => request?.abort())
function triple(c: { throttle: number; brake: number; steer: number }) {
  return [c.throttle, c.brake, c.steer].map(n => n.toFixed(5)).join(' / ')
}
</script>

<template>
  <section class="control" data-testid="run-frame-control" aria-label="归档帧控制量" aria-live="polite">
    <strong>原生帧 {{ item.frame }} · {{ item.simulationTime.toFixed(6) }} s</strong>
    <p v-if="error" role="alert">控制量不可用 · {{ error }} <button type="button" @click="read">重读本帧</button></p>
    <p v-else-if="!detail" role="status">正在核对本帧控制记录…</p>
    <template v-else-if="detail.mode === 'single-ai'">
      <p>{{ detail.actorId ? '自车 Actor #' + detail.actorId : '缺少自车测量' }} · 执行请求 {{ detail.commandId }}</p>
      <template v-if="detail.issued">
        <p>{{ detail.issued.source === 'algorithm' ? '算法下发指令' : '外部下发指令' }} · 油门 / 制动 / 转向 {{ triple(detail.issued) }}</p>
        <p class="muted">该记录仅包含下发值，缺少原生执行器回读。</p>
      </template>
      <p v-else>本帧没有归档下发控制量。</p>
    </template>
    <template v-else>
      <p>输入帧 {{ detail.inputFrame }} → 执行帧 {{ item.frame }} · 控制量顺序为油门 / 制动 / 转向</p>
      <div class="grid">
        <table aria-label="逐车调度指令与原生回读">
          <thead><tr><th>车辆 / Actor</th><th>调度指令</th><th>目标 / 实测 m/s</th><th>下发控制量</th><th>原生回读</th><th>执行回执</th></tr></thead>
          <tbody><tr v-for="v in detail.vehicles" :key="v.vutId">
            <th>{{ v.vutId }} / #{{ v.actorId }}</th>
            <td>{{ commands[v.command.action] }}</td>
            <td>{{ v.command.targetSpeedMps.toFixed(3) }} / {{ v.speedMps.toFixed(3) }}</td>
            <td>{{ triple(v.requestedControl) }}</td><td>{{ triple(v.control) }}</td>
            <td><details><summary>已确认</summary>{{ v.ack.commandId }}</details></td>
          </tr></tbody>
        </table>
      </div>
    </template>
  </section>
</template>

<style scoped>
.control { margin: 8px 0; padding: 8px; background: var(--aw-color-panel-secondary); overflow-wrap: anywhere; }
p { margin: 4px 0; }
.muted { color: var(--aw-color-text-secondary); }
[role=alert] { color: var(--aw-color-warning); }
.grid { overflow-x: auto; }
table { width: 100%; font-variant-numeric: tabular-nums; text-align: left; border-collapse: collapse; }
th, td { white-space: nowrap; padding: 5px 8px; border-bottom: 1px solid var(--aw-color-border); }
details { max-width: 180px; white-space: normal; }
button, summary { color: var(--aw-color-info); cursor: pointer; }
button { border: 1px solid var(--aw-color-border); padding: 4px 8px; font: inherit; background: var(--aw-color-panel); }
</style>
