<script setup lang="ts">
import { onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { api } from '../api/index'
import { type RunTimelinePage } from '../contracts/index'
import RunFrameControl from './RunFrameControl.vue'

const props = defineProps<{ runId: string; mode: RunTimelinePage['mode'] }>()
const page = shallowRef<RunTimelinePage>(), busy = ref(false), error = ref(''), expanded = ref(false)
const limit = 25
const selected = shallowRef<RunTimelinePage['frames'][number]>()
let offset = 0, request: AbortController | undefined
const list = (values: string[]) => Array.isArray(values) && values.every(v => typeof v === 'string' && v.trim())
async function load(start: number) {
  request?.abort()
  const owner = request = new AbortController()
  const { runId, mode } = props
  const total = page.value?.total
  offset = start
  selected.value = undefined
  busy.value = true
  page.value = undefined
  error.value = ''
  try {
    const data = await api.runTimeline(runId, start, limit, owner.signal)
    if (owner.signal.aborted) return
    if (data?.runId !== runId || data.mode !== mode || data.offset !== start || !Number.isSafeInteger(data.total)
      || data.total < start || total !== undefined && data.total !== total || !Array.isArray(data.frames)
      || data.frames.length !== Math.min(limit, data.total - start) || !data.frames.every((f, i, rows) => {
        const prev = rows[i - 1]
        return Number.isSafeInteger(f?.frame) && f.frame >= 0 && Number.isSafeInteger(f.step) && f.step >= start + i + 1
          && (mode !== 'multi-vut' || f.step === start + i + 1) && Number.isFinite(f.simulationTime)
          && (!prev || f.frame > prev.frame && f.frame - prev.frame === f.step - prev.step && f.simulationTime > prev.simulationTime)
          && list(f.events) && list(f.alerts) && typeof f.objectSha256 === 'string' && /^[a-f0-9]{64}$/.test(f.objectSha256)
      })) throw new Error('时间线与 Run 身份、模式、时钟或归档范围不符')
    page.value = data
  } catch (e) {
    if (!owner.signal.aborted) error.value = e instanceof Error ? e.message : String(e)
  } finally { if (!owner.signal.aborted) busy.value = false }
}
function clear() {
  request?.abort()
  selected.value = undefined
  page.value = undefined
  busy.value = false
  error.value = ''
}
watch([() => props.runId, () => props.mode, expanded], () => {
  clear()
  if (expanded.value && props.runId) void load(0)
}, { flush: 'sync' })
onBeforeUnmount(clear)
</script>

<template>
  <section v-if="runId" class="timeline" data-testid="run-timeline" aria-label="统一 Run 时间线">
    <button type="button" :aria-expanded="expanded" @click="expanded = !expanded">{{ expanded ? '收起' : '查看' }}统一 Run 时间线</button>
    <template v-if="expanded">
      <span> · {{ runId }} · {{ mode === 'multi-vut' ? '四车云控' : '单车 AI' }} · 只读归档</span>
      <p v-if="busy" role="status">正在核对归档索引…</p>
      <p v-else-if="error" role="alert">时间线不可用 · {{ error }} <button type="button" @click="load(offset)">重读时间线</button></p>
      <p v-else-if="page?.total === 0">该 Run 没有已归档的执行帧。</p>
      <template v-else-if="page">
        <nav aria-label="时间线翻页">
          <button type="button" :disabled="!page.offset" @click="load(page.offset - limit)">上一段</button>
          {{ page.offset + 1 }}–{{ page.offset + page.frames.length }} / {{ page.total }} 帧
          <button type="button" :disabled="page.offset + limit >= page.total" @click="load(page.offset + limit)">下一段</button>
        </nav>
        <RunFrameControl v-if="selected" :run-id="page.runId" :mode="page.mode" :item="selected" />
        <div class="scroll">
          <table aria-label="逐帧事件与告警">
            <thead><tr><th>执行步</th><th>原生帧</th><th>仿真时间 s</th><th>控制量</th><th>事件</th><th>告警</th><th>帧对象</th></tr></thead>
            <tbody><tr v-for="item in page.frames" :key="item.frame">
              <td>{{ item.step }}</td><td>{{ item.frame }}</td><td>{{ item.simulationTime.toFixed(6) }}</td>
              <td><button type="button" :aria-label="(selected === item ? '收起' : '查看') + '帧 ' + item.frame + ' 控制量'"
                :aria-expanded="selected === item" @click="selected = selected === item ? undefined : item">
                {{ selected === item ? '收起' : '查看' }}
              </button></td>
              <td>{{ item.events.join('、') || '—' }}</td>
              <td :class="{ warning: item.alerts.length }">{{ item.alerts.join('、') || '—' }}</td>
              <td><details><summary>SHA-256</summary><code>{{ item.objectSha256 }}</code></details></td>
            </tr></tbody>
          </table>
        </div>
      </template>
    </template>
  </section>
</template>

<style scoped>
.timeline { min-width: 0; margin: 8px 0; font-size: 12px; line-height: 1.5; overflow-wrap: anywhere; }
button { padding: 5px 9px; color: var(--aw-color-info); background: var(--aw-color-panel-secondary);
  border: 1px solid var(--aw-color-border); border-radius: 4px; font: inherit; }
button:enabled, summary { cursor: pointer; }
button:disabled { opacity: .5; }
nav { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 8px 0; }
.scroll { overflow: auto; max-height: min(40vh, 340px); }
table { width: 100%; min-width: 510px; text-align: left; border-collapse: collapse; font-variant-numeric: tabular-nums; }
th { position: sticky; top: 0; background: var(--aw-color-panel-secondary); white-space: nowrap; }
th, td { padding: 6px; border-bottom: 1px solid var(--aw-color-border); }
code { display: block; width: 132px; }
[role=alert], .warning { color: var(--aw-color-warning); }
</style>
