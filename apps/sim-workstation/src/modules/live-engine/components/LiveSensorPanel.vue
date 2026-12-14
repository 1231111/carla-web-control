<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { normalizeTelemetry, SENSOR_KEYS } from '../models/presentation/telemetry.mjs'
import { normalizeDetection } from '../models/presentation/detection.mjs'
import { ReadableTelemetrySampler } from '../models/presentation/readableTelemetry.mjs'
import { UpdateDelaySampler } from '../models/presentation/updateDelay.mjs'
import { buildSensorCard } from '../models/presentation/sensorCards'

const props = defineProps<{ status: any | null; telemetry: any | null; connected: boolean;
  statusReceivedAtMs: number; telemetryReceivedAtMs: number; sensorFeed?: any; channels?: string[] }>()
const sampler = new ReadableTelemetrySampler(), delaySampler = new UpdateDelaySampler()
const cards = shallowRef<ReturnType<typeof buildSensorCard>[]>([])
const detection = computed(() => props.sensorFeed && Object.prototype.hasOwnProperty.call(props.sensorFeed, 'detection')
  ? props.sensorFeed.detection : props.status?.camera_detection ?? null)
const localDetectionAt = ref(performance.now())
watch(detection, () => { localDetectionAt.value = performance.now() }, { flush: 'sync' })
function update() {
  const now = performance.now(), session = props.sensorFeed?.session ?? props.status?.sensor_session
  const connected = props.connected && session?.active !== false
  const world = session?.world_id ?? props.status?.world_id, parent = session?.ego_id ?? props.status?.ego?.id
  const sourceKey = world == null ? null : `${world}:${parent ?? ''}`
  const telemetry = props.telemetry ?? props.sensorFeed?.telemetry
  const sensors = normalizeTelemetry(telemetry, { connected, now, snapshotReceivedAtMs: props.telemetryReceivedAtMs })
  const cameraDetection = normalizeDetection(detection.value, { connected, now, cameraId: sensors.camera.sensorId,
    parentId: sensors.camera.parentId, receivedAtMs: props.sensorFeed?.detectionReceivedAtMs ?? localDetectionAt.value })
  const display = sampler.update(sensors, cameraDetection, { now, connected, sourceKey, rawSensors: telemetry?.sensors })
  const delays = delaySampler.update(telemetry, { now, connected, sourceKey, receivedAtMs: props.telemetryReceivedAtMs })
  const camera = telemetry?.sensors?.camera
  const result = display.detection
  const pairedDetection = result && (camera?.sensor_id == null || camera.sensor_id === result.cameraId)
    && (camera?.parent_id == null || camera.parent_id === result.parentId)
    && (camera?.generation == null || camera.generation === result.generation) ? result : null
  cards.value = SENSOR_KEYS.filter(key => !props.channels || props.channels.includes(key)).map(key => buildSensorCard(display.sensors[key], key === 'camera' ? pairedDetection : null,
    delays[key], props.status?.current_map ?? ''))
}
watch([() => props.status, () => props.telemetry, () => props.sensorFeed, () => props.connected], update, { immediate: true })
let interval: ReturnType<typeof setInterval> | undefined
onMounted(() => { interval = setInterval(update, 100) })
onBeforeUnmount(() => { clearInterval(interval) })
</script>

<template>
  <section class="live-sensor-panel" data-testid="live-sensor-panel" aria-label="传感器测量，读数每秒更新，延迟每3秒更新">
    <article v-for="card in cards" :key="card.key" class="live-sensor-card" :data-sensor="card.key" :title="card.details" :aria-label="`${card.title} 传感器数据`">
      <header><div class="sensor-name"><span class="sensor-icon" aria-hidden="true">{{ card.icon }}</span><h3>{{ card.title }}</h3><span class="sensor-subtitle">{{ card.subtitle }}</span></div>
        <span class="update-delay" :data-delay-ms="card.delayMs">更新延迟 <b>{{ card.delay }}</b></span></header>
      <div class="sensor-body">
        <template v-if="card.available">
          <div v-if="card.proximity.length" class="proximity-values"><div v-for="reading in card.proximity" :key="reading.position"><span>{{ reading.position }}</span><strong>{{ reading.label }}</strong></div></div>
          <dl class="sensor-readings"><div v-for="row in card.rows" :key="row.label"><dt>{{ row.label }}</dt><dd>{{ row.value }}</dd></div></dl>
          <div v-if="card.histogram" class="distance-histogram"><svg viewBox="0 0 224 28" role="img" aria-label="点云返回距离分布，基于展示样本"><line x1="0" y1="27" x2="224" y2="27" stroke="currentColor" opacity=".3"/><rect v-for="(value,index) in card.histogram.bins" :key="index" :x="index * 14 + 1" :y="27 - value / Math.max(1, ...card.histogram.bins) * 24" width="11" :height="value / Math.max(1, ...card.histogram.bins) * 24" rx="1"/></svg><span>距离分布 · 展示样本</span></div>
          <div v-if="card.note" class="sensor-note" :title="card.noteTitle">{{ card.note }}</div>
        </template>
        <div v-else class="sensor-empty"><strong>{{ card.emptyTitle }}</strong><span>{{ card.emptyMessage }}</span></div>
      </div>
    </article>
  </section>
</template>

<style scoped>
.live-sensor-panel { display: grid; grid-template-columns: repeat(6,minmax(0,1fr)); flex: none; gap: 1px; background: #273547; border-bottom: 1px solid #334155; color: #f8fafc; }
.live-sensor-card { background: #111b2a; min-width: 0; overflow: hidden; }.live-sensor-card header { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px; padding: 10px 12px 8px; min-height: 32px; box-sizing: border-box; }.sensor-name { display: flex; align-items: center; gap: 6px; min-width: 0; }.sensor-name h3 { font-size: 12px; margin: 0; font-weight: 600; }.sensor-icon { font-size: 18px; color: #72c8ee; width: 20px; text-align: center; }.sensor-subtitle { font-size: 10px; color: #8498b1; white-space: nowrap; }.update-delay { font-size: 9px; color: #94a3b8; white-space: nowrap; font-variant-numeric: tabular-nums; }.update-delay b { font-weight: 400; color: #bdcadb; margin-left: 3px; }
.sensor-body { padding: 4px 12px 10px; height: 140px; box-sizing: border-box; overflow: hidden; }.sensor-readings { margin: 0; }.sensor-readings > div { display: flex; justify-content: space-between; gap: 6px; padding: 5px 0; font-size: 11px; min-height: 21px; box-sizing: border-box; }.sensor-readings dt { color: #92a5bb; white-space: nowrap; }.sensor-readings dd { margin: 0; color: #e3edf8; font-variant-numeric: tabular-nums; white-space: nowrap; }.sensor-readings > div:first-child dd { color: #f0f6ff; }.sensor-empty { height: 100%; display: flex; justify-content: center; align-items: flex-start; flex-direction: column; gap: 9px; font-size: 10px; color: #6f839b; }.sensor-empty strong { font-size: 12px; font-weight: 400; color: #94a3b8; }.sensor-note { font-size: 9px; color: #7890a9; margin-top: 9px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }.distance-histogram { margin-top: 5px; }.distance-histogram svg { width: 100%; height: 25px; color: #72c8ee; fill: #438bab; }.distance-histogram span { color: #71869f; font-size: 9px; }.proximity-values { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 7px 5px; margin-bottom: 5px; }.proximity-values > div { display: flex; gap: 4px; align-items: center; font-size: 10px; }.proximity-values span { color: #71869f; font-size: 9px; }.proximity-values strong { font-weight: 400; color: #dae6f3; white-space: nowrap; }
@media(max-width:1600px) { .sensor-subtitle { display: none; }.live-sensor-card header { padding: 9px 9px 6px; }.sensor-body { padding: 4px 9px 10px; }.sensor-readings > div { font-size: 10px; }.sensor-name { gap: 3px; }.sensor-icon { width: 15px; font-size: 15px; }.sensor-name h3 { font-size: 11px; }.update-delay { font-size: 9px; } }
@media(max-width:1100px) { .live-sensor-panel { grid-template-columns: repeat(3,minmax(0,1fr)); }.sensor-body { height: 122px; } }
.live-sensor-card[data-sensor="camera"] .sensor-readings > div { min-height: 18px; padding: 2px 0; line-height: 14px; }
.live-sensor-card[data-sensor="camera"] .sensor-note { margin-top: 4px; }
</style>
