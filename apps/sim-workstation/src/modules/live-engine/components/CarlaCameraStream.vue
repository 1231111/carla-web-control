<script setup lang="ts">
import { computed, onBeforeUnmount, shallowRef, ref, watch } from 'vue'
import { AwButton, AwPanel, AwSelect } from '../../../shared/components'
import type { LiveObject } from '../models/merge'
import { finiteNumber, formatNumber } from '../models/presentation/telemetry.mjs'
import { liveEngineApi } from '../services/liveEngine'

const props = defineProps<{ status: LiveObject | null; locked: boolean }>()
const emit = defineEmits<{ changed: [] }>()
const options = [
  { value: 'fast', label: '低延迟 · 540p15' },
  { value: 'balanced', label: '均衡 · 720p20' },
  { value: '720p30', label: '均衡 · 720p30' },
  { value: 'sharp', label: '高清 · 720p20' },
  { value: 'ultra', label: '超清 · 900p24' },
  { value: '2k', label: '2K 超清 · 1440p15' },
]
const stream = computed(() => props.status?.stream)
const ego = computed(() => props.status?.ego?.id)
const camera = computed(() => props.status?.camera_geometry?.camera_id)
const origin = computed(() => JSON.stringify([props.status?.connected, props.status?.connected_at,
  props.status?.world_id ?? props.status?.sensor_session?.world_id, ego.value]))
const observedHz = computed(() => {
  const measured = props.status?.sensor_telemetry?.sensors?.camera
  return props.status?.connected === true && camera.value != null && measured?.sensor_id === camera.value
    && measured?.parent_id === ego.value && ['live', 'delayed'].includes(measured?.status)
    ? finiteNumber(measured?.measured_hz) : null
})
const selected = ref<string | number | null>(stream.value?.preset ?? null)
watch(() => stream.value?.preset, value => { selected.value = value ?? null })
const pending = shallowRef<{ id: string; preset: string; previousCamera: number } | null>(null)
const busy = ref(false), error = ref(''), notice = ref('')
const onHold = computed(() => props.status?.safety?.emergency_stop === true)
const blocked = computed(() => props.locked || busy.value || pending.value !== null
  || onHold.value || props.status?.connected !== true || ego.value == null || camera.value == null
  || ['queued', 'running'].includes(props.status?.operation?.status)
  || Number(props.status?.operation_queue?.pending_count ?? 0) > 0)
const canApply = computed(() => !blocked.value && selected.value !== stream.value?.preset
  && options.some(option => option.value === selected.value))
let controller: AbortController | null = null
watch(origin, () => {
  controller?.abort()
  pending.value = null
  notice.value = ''
  selected.value = stream.value?.preset ?? null
}, { flush: 'sync' })
watch([() => props.status, pending], () => {
  const request = pending.value
  if (!request) return
  const history = props.status?.operation_queue?.history
  const operations = [props.status?.operation, props.status?.operation_queue?.current, ...(Array.isArray(history) ? history : [])]
  const result = operations.find(item => item?.id === request.id && ['succeeded', 'failed', 'cancelled'].includes(item.status))
  if (result?.status === 'failed' || result?.status === 'cancelled') {
    error.value = String(result.result?.error || '引擎未能完成相机重挂，请核对当前档位。')
  } else if (result?.status === 'succeeded' && stream.value?.preset === request.preset
    && camera.value != null && camera.value !== request.previousCamera) {
    notice.value = '已确认新相机档位。采集帧率以实测读数为准。'
  } else return
  pending.value = null
})
async function apply() {
  const preset = selected.value, expected = props.status
  if (typeof preset !== 'string' || !expected || !canApply.value) return
  const previousCamera = camera.value
  const request = new AbortController()
  controller = request; busy.value = true; notice.value = ''; error.value = ''
  try {
    const id = await liveEngineApi.setCameraPreset(preset, expected, request.signal)
    if (request.signal.aborted) return
    pending.value = { id, preset, previousCamera }
    emit('changed')
  } catch (cause) {
    if (!request.signal.aborted) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (controller === request) { controller = null; busy.value = false }
  }
}
onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <AwPanel title="车载相机">
    <div class="camera-stream" data-testid="carla-camera-stream">
      <dl>
        <dt>当前档位</dt><dd>{{ options.find(option => option.value === stream?.preset)?.label ?? '—' }}</dd>
        <dt>配置目标</dt><dd>{{ stream?.width && stream?.height && stream?.fps ? `${stream.width}×${stream.height} · ${stream.fps} FPS` : '—' }}</dd>
        <dt>实测采集</dt><dd data-testid="camera-measured-fps">{{ observedHz === null ? '—' : `${formatNumber(observedHz)} FPS` }}</dd>
      </dl>
      <div class="actions">
        <AwSelect v-model="selected" :options="options" :disabled="blocked" :clearable="false" aria-label="车载相机档位" data-testid="camera-preset" />
        <AwButton :disabled="!canApply" data-testid="camera-preset-apply" @click="apply">应用相机档位</AwButton>
      </div>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <p v-else-if="pending" class="hint" role="status">已提交相机重挂，等待确认。</p>
      <p v-else-if="notice" class="hint" role="status">{{ notice }}</p>
      <p v-else-if="onHold" class="hint">当前会话触发了安全停车锁，相机切档不可用。</p>
      <p v-else class="hint">切档会重新挂载相机，画面会短暂中断。</p>
    </div>
  </AwPanel>
</template>

<style scoped>
.camera-stream { display: grid; gap: 10px; }
dl { display: grid; grid-template-columns: 90px minmax(0, 1fr); gap: 8px; margin: 0; font-size: 12px; }
dd, p { margin: 0; }
dt, .hint { color: var(--aw-color-text-secondary); }
.actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.actions :deep(.aw-select) { min-width: 140px; max-width: 220px; flex: 1; }
.hint, .error { font-size: 12px; line-height: 1.7; }
.error { color: var(--aw-color-danger); }
</style>
