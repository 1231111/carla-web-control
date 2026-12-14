<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import LiveDrivingViewport from '../../live-engine/components/LiveDrivingViewport.vue'
import LiveSensorPanel from '../../live-engine/components/LiveSensorPanel.vue'
import { formatDrivingValue } from '../../live-engine/models/presentation/drivingMetrics.mjs'
const LiveLidarViewport = defineAsyncComponent(() => import('../../live-engine/components/LiveLidarViewport.vue'))
const props = withDefaults(defineProps<{ sensors?: boolean }>(), { sensors: false })
const live = useLiveEngineStore()
const mapName = computed(() => {
  const path = live.status?.current_map
  return typeof path === 'string' && path.split('/').pop() || '地图待核验'
})
const viewport = ref<HTMLElement>()
const strip = ref<HTMLElement>()
watch(() => props.sensors, (shown) => {
  if (shown) strip.value?.scrollIntoView?.({ block: 'nearest' })
}, { flush: 'post' })
const error = ref('')
async function fullscreen() {
  try {
    error.value = ''
    if (document.fullscreenElement) await document.exitFullscreen()
    else if (viewport.value?.requestFullscreen) await viewport.value.requestFullscreen()
    else error.value = '当前浏览器不支持全屏'
  } catch { error.value = '无法进入全屏，请检查浏览器权限' }
}
defineExpose({ fullscreen })
</script>
<template>
  <div ref="viewport" class="viewport" data-testid="bench-viewport">
    <LiveDrivingViewport preview :status="live.vehicleStatus || live.status" :telemetry="live.telemetry"
      :sensor-feed="live.sensorFeed" :connected="live.connected" :status-received-at-ms="live.vehicleReceivedAtMs || live.statusReceivedAtMs"
      :telemetry-received-at-ms="live.telemetryReceivedAtMs">
      <template #preview="{ metrics, spectator }">
        <div v-if="!spectator" class="map" :title="live.status?.current_map">
          <small>SCENE / 场景</small><strong>{{ mapName }}</strong>
          <span v-if="live.status?.ego">自车 #{{ live.status.ego.id }} · {{ live.status.ego.type || '车型待核验' }}</span>
        </div>
        <div v-if="!spectator" class="hud">
          <div><small>EGO SPEED</small><b>{{ formatDrivingValue(metrics.speedKmh) }}</b> km/h</div>
          <div><small>STEER</small><b>{{ formatDrivingValue(metrics.steeringInput, 2) }}</b></div>
          <div><small>BRAKE</small><b>{{ metrics.brakeInput == null ? '--' : Math.round(metrics.brakeInput * 100) }}</b> %</div>
          <span v-if="metrics.retained">{{ metrics.displayStatus }}</span>
        </div>
      </template>
    </LiveDrivingViewport>
    <slot />
    <section v-if="sensors" ref="strip" class="sensor-strip" data-testid="bench-sensors" aria-label="传感器小窗">
      <div class="point-cloud" data-sensor="lidar">
        <LiveLidarViewport :connected="live.connected" :actors="live.actors"
          :ego="live.vehicleStatus?.ego || live.status?.ego || null" :actor-ego="live.actorEgo"
          :current-map="live.status?.current_map || ''" :world-id="live.sensorFeed?.session?.world_id ?? live.status?.sensor_session?.world_id ?? live.status?.connection_health?.world_id ?? null"
          :camera-geometry="live.status?.camera_geometry || null" />
      </div>
      <LiveSensorPanel :channels="['radar', 'gnss', 'imu']" :status="live.status"
        :telemetry="live.telemetry" :sensor-feed="live.sensorFeed" :connected="live.connected"
        :status-received-at-ms="live.statusReceivedAtMs" :telemetry-received-at-ms="live.telemetryReceivedAtMs" />
    </section>
    <p v-if="error" role="alert">{{ error }}</p>
  </div>
</template>
<style scoped>
.viewport { position: relative; display: grid; grid-template-columns: minmax(0, 1fr);
  grid-template-rows: clamp(440px, 56vh, 640px); gap: 8px; min-width: 0; container-type: inline-size; }
.viewport:fullscreen { grid-template-rows: minmax(240px, 1fr); width: 100%; height: 100%; overflow: auto; background: #101212; }
.viewport:fullscreen :deep(.deck) { display: none; }
.viewport .live-driving, .point-cloud, .sensor-strip :deep(.live-sensor-card) {
  min-width: 0; min-height: 0; border: 1px solid var(--bench-edge); border-radius: 6px; overflow: hidden;
}
.sensor-strip { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; grid-auto-rows: minmax(178px, auto); }
.sensor-strip .live-sensor-panel { display: contents; }
.sensor-strip :deep(.live-sensor-card) { background: var(--aw-color-panel); color: var(--aw-color-text-primary); }
.sensor-strip :deep(.sensor-icon) { color: var(--aw-color-primary); }
.sensor-strip :deep(:is(.sensor-name .sensor-subtitle, .update-delay, .sensor-readings dt, .sensor-empty, .sensor-note)) {
  color: var(--aw-color-text-secondary);
}
.sensor-strip :deep(.sensor-readings dd) { white-space: normal; text-align: right; overflow-wrap: anywhere; }
.sensor-strip :deep(.sensor-body) { height: auto; min-height: 130px; }
.sensor-strip :deep(.sensor-empty) { min-height: 105px; }
.point-cloud { position: relative; }
.point-cloud :deep(.live-lidar) { position: absolute; inset: 0; min-height: 0; }
.point-cloud :deep(.lidar-heading) { padding: 8px 10px; background: linear-gradient(#0e1214ed, #0e121499 75%, transparent); }
.point-cloud :deep(.lidar-heading strong) { font-size: 12px; }
.point-cloud :deep(.lidar-heading small) { margin-top: 1px; }
.point-cloud :deep(:is(.lidar-toolbar, .lidar-navigation-help, .lidar-color-key)) { display: none; }
.point-cloud :deep(.lidar-caption) { inset: auto 0 0; gap: 2px 8px; padding: 5px 9px; background: #101413d9; }
.point-cloud :deep(.lidar-empty) { inset: 49px 8px 32px; overflow: auto; justify-content: safe center; gap: 4px; }
.point-cloud :deep(.lidar-empty strong) { font-size: 12px; overflow-wrap: anywhere; }
.point-cloud :deep(.lidar-notice) { top: 50px; left: 9px; right: 9px; }
.viewport :deep(.camera-modes) { background: #121716dc; border-color: var(--bench-edge); }
.viewport :deep(.camera-modes button) { color: #e6ece8; }
.viewport :deep(.camera-modes button[aria-pressed=true]) { background: #23553e; color: #b8f6d4; }
.viewport :deep(.retained-image) { background: #101413d9; color: #eed4a1; bottom: 8px; }
.viewport :deep(.live-driving) { background: radial-gradient(ellipse at center, #1d2825, #101413 80%); }
.viewport :deep(.camera-symbol) { color: var(--aw-color-primary); }
.viewport :deep(.camera-empty) { color: var(--aw-color-text-secondary); }
.map, .hud { pointer-events: none; position: absolute; left: 10px; background: #101413dc; padding: 9px 13px; border-radius: 6px;
  border: 1px solid #ffffff26; font-size: 11px; color: #bec9c3; }
.map { top: 10px; max-width: min(280px, calc(100% - 165px)); }
.map strong, .map span { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.map strong { font-size: 13px; color: #fff; margin: 2px 0; }
.hud { bottom: 10px; max-width: calc(100% - 20px); display: flex; gap: 5px 16px; flex-wrap: wrap; align-items: center; font-variant-numeric: tabular-nums; }
.hud b { font-size: 22px; color: #fff; line-height: 1.18; }
.hud span { color: #ffce8a; }
small { display: block; color: #b0beb6; font: 10px/1.5 var(--bench-mono); letter-spacing: .12em; }
.viewport :deep(.live-driving:has(.retained-image) .hud) { bottom: 42px; }
p { position: absolute; top: 45px; right: 10px; background: #101413; padding: 8px; color: #ffce8a; }
@media (max-width: 850px) {
  .viewport { grid-template-rows: clamp(240px, 52vw, 440px); }
}
@container (max-width: 960px) {
  .sensor-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@container (max-width: 510px) {
  .sensor-strip { grid-template-columns: minmax(0, 1fr); }
  .map { display: none; }
  .hud { padding: 6px; gap: 2px 10px; }
  .hud b { font-size: 15px; }
}
</style>
