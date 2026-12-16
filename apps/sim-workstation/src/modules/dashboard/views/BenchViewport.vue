<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import LiveDrivingViewport from '../../live-engine/components/LiveDrivingViewport.vue'
import LiveSensorPanel from '../../live-engine/components/LiveSensorPanel.vue'
import { formatDrivingValue } from '../../live-engine/models/presentation/drivingMetrics.mjs'
const LiveLidarViewport = defineAsyncComponent(() => import('../../live-engine/components/LiveLidarViewport.vue'))
const props = withDefaults(defineProps<{ sensors?: boolean; vehicle?: string; map?: string; model?: string }>(), { sensors: false })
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
    <div v-if="!live.connected" class="waiting" data-testid="viewport-waiting">
      <strong>等待仿真引擎连接</strong>
      <p>通道状态：{{ live.wsState || '待核验' }}<span v-if="live.lastError"> · {{ live.lastError }}</span></p>
      <dl>
        <div><dt>场景</dt><dd>{{ map || '地图待核验' }}</dd></div>
        <div><dt>车辆</dt><dd>{{ vehicle || '车型待核验' }}</dd></div>
        <div><dt>模型</dt><dd>{{ model || '暂无运行绑定' }}</dd></div>
      </dl>
      <p class="hint">连接后此处显示真实相机画面与目标检测；配置可先在下方槽位完成，不必等连接。</p>
      <button type="button" @click="live.refresh()">立即重连</button>
    </div>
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
  grid-template-rows: clamp(340px, 44vh, 540px); gap: 6px; min-width: 0; container-type: inline-size; }
.viewport:fullscreen { grid-template-rows: minmax(240px, 1fr); width: 100%; height: 100%; overflow: auto; background: #0e1011; }
.viewport:fullscreen :deep(.deck) { display: none; }
.viewport .live-driving, .point-cloud, .sensor-strip :deep(.live-sensor-card) {
  min-width: 0; min-height: 0; border: 1px solid var(--bench-edge); border-radius: 4px; overflow: hidden; }
.viewport .live-driving { box-shadow: inset 0 0 0 1px rgb(0 0 0 / 45%); }
.sensor-strip { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; grid-auto-rows: minmax(172px, auto); }
.sensor-strip .live-sensor-panel { display: contents; }
.sensor-strip :deep(.live-sensor-card) { background: var(--bench-surface-2); color: var(--aw-color-text-primary); }
.sensor-strip :deep(.sensor-icon) { color: var(--aw-color-primary); }
.sensor-strip :deep(:is(.sensor-name .sensor-subtitle, .update-delay, .sensor-readings dt, .sensor-empty, .sensor-note)) {
  color: var(--aw-color-text-secondary); }
.sensor-strip :deep(.sensor-readings dd) { white-space: normal; text-align: right; overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums; }
.sensor-strip :deep(.sensor-body) { height: auto; min-height: 126px; }
.sensor-strip :deep(.sensor-empty) { min-height: 100px; }
.point-cloud { position: relative; }
.point-cloud :deep(.live-lidar) { position: absolute; inset: 0; min-height: 0; }
.point-cloud :deep(.lidar-heading) { padding: 8px 10px; background: linear-gradient(#0d1113ed, #0d111399 75%, transparent); }
.point-cloud :deep(.lidar-heading strong) { font-size: 12px; letter-spacing: .05em; }
.point-cloud :deep(.lidar-heading small) { margin-top: 1px; }
.point-cloud :deep(:is(.lidar-toolbar, .lidar-navigation-help, .lidar-color-key)) { display: none; }
.point-cloud :deep(.lidar-caption) { inset: auto 0 0; gap: 2px 8px; padding: 5px 9px; background: rgb(13 17 19 / 88%);
  font-variant-numeric: tabular-nums; }
.point-cloud :deep(.lidar-empty) { inset: 49px 8px 32px; overflow: auto; justify-content: safe center; gap: 4px; }
.point-cloud :deep(.lidar-empty strong) { font-size: 12px; overflow-wrap: anywhere; }
.point-cloud :deep(.lidar-notice) { top: 50px; left: 9px; right: 9px; }
.viewport :deep(.camera-modes) { background: rgb(16 20 22 / 88%); border-color: var(--bench-edge); border-radius: 4px; }
.viewport :deep(.camera-modes button) { color: #e6ece8; }
.viewport :deep(.camera-modes button[aria-pressed=true]) { background: #1f4d36; color: #b8f6d4; }
.viewport :deep(.retained-image) { background: rgb(13 17 19 / 88%); color: #eed4a1; bottom: 8px; }
.viewport :deep(.live-driving) { background: radial-gradient(ellipse at center, #1c2622, #0f1314 82%); }
.viewport :deep(.camera-symbol) { color: var(--aw-color-primary); }
.viewport :deep(.camera-empty) { color: var(--aw-color-text-secondary); }
.map, .hud { pointer-events: none; position: absolute; left: 10px; background: rgb(13 17 19 / 86%);
  padding: 8px 12px; border-radius: 4px; border: 1px solid rgb(255 255 255 / 14%);
  border-left: 2px solid var(--aw-color-primary); font-size: 11px; color: #bec9c3;
  backdrop-filter: blur(3px); }
.map { top: 10px; max-width: min(280px, calc(100% - 165px)); }
.map strong, .map span { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.map strong { font-size: 13px; color: #fff; margin: 2px 0; }
.hud { bottom: 10px; max-width: calc(100% - 20px); display: flex; gap: 5px 18px; flex-wrap: wrap;
  align-items: center; font-variant-numeric: tabular-nums; }
.hud b { font: 600 22px var(--bench-mono); color: #fff; line-height: 1.18; }
.hud span { color: #ffce8a; }
small { display: block; color: #9fb0a6; font: 10px/1.5 var(--bench-mono); letter-spacing: .14em; }
.viewport :deep(.live-driving:has(.retained-image) .hud) { bottom: 42px; }
.waiting { position: absolute; inset: 0 auto auto 0; width: 100%; height: clamp(340px, 44vh, 540px);
  display: grid; place-content: center; gap: 8px; text-align: center; padding: 20px;
  background: repeating-linear-gradient(0deg, rgb(255 255 255 / 2%) 0 1px, transparent 1px 44px),
    repeating-linear-gradient(90deg, rgb(255 255 255 / 2%) 0 1px, transparent 1px 44px),
    radial-gradient(ellipse at center, #1d2823, #101314 78%); }
.waiting strong { font-size: 17px; letter-spacing: .04em; }
.waiting p { position: static; background: none; padding: 0; color: var(--bench-muted); font-size: 12px; }
.waiting dl { display: flex; gap: 10px; justify-content: center; flex-wrap: wrap; margin: 4px 0; }
.waiting dl div { border: 1px solid var(--bench-edge); border-radius: 4px; padding: 6px 14px; background: rgb(13 17 19 / 72%); }
.waiting dt { font: 10px var(--bench-mono); letter-spacing: .12em; color: var(--bench-faint); }
.waiting dd { margin: 2px 0 0; font-size: 13px; font-weight: 600; }
.waiting button { justify-self: center; padding: 6px 18px; border-radius: 4px; cursor: pointer;
  border: 1px solid rgb(53 208 127 / 55%); background: var(--bench-accent-dim); color: #8fe6b6; font-size: 12.5px; }
p { position: absolute; top: 45px; right: 10px; background: #101314; padding: 8px; color: #ffce8a; }
@media (max-width: 850px) { .viewport { grid-template-rows: clamp(240px, 52vw, 440px); } }
@container (max-width: 960px) { .sensor-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@container (max-width: 510px) {
  .sensor-strip { grid-template-columns: minmax(0, 1fr); }
  .map { display: none; }
  .hud { padding: 6px; gap: 2px 10px; }
  .hud b { font-size: 15px; }
}
</style>
