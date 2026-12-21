<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import LiveDrivingViewport from '../../live-engine/components/LiveDrivingViewport.vue'
import LiveSensorPanel from '../../live-engine/components/LiveSensorPanel.vue'
import ManualTakeover from '../../live-engine/components/ManualTakeover.vue'
import type { ManualSteeringDisplay } from '../../live-engine/services/keyboardDriving'
const LiveLidarViewport = defineAsyncComponent(() => import('../../live-engine/components/LiveLidarViewport.vue'))
const props = withDefaults(defineProps<{ sensors?: boolean; single?: boolean; locked?: boolean }>(), { sensors: false })
const emit = defineEmits<{ 'close-sensors': []; active: [value: boolean] }>()
const live = useLiveEngineStore()
const manualSteering = ref<ManualSteeringDisplay | null>(null)
const showManual = computed(() => props.single && live.connected && !!live.status?.ego?.id)
watch(showManual, show => { if (!show) { manualSteering.value = null; emit('active', false) } })
const viewport = ref<HTMLElement>()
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
    <LiveDrivingViewport :preview="!live.connected || !live.status?.ego?.id" :manual-steering="manualSteering"
      :status="live.vehicleStatus || live.status" :telemetry="live.telemetry"
      :sensor-feed="live.sensorFeed" :connected="live.connected" :status-received-at-ms="live.vehicleReceivedAtMs || live.statusReceivedAtMs"
      :telemetry-received-at-ms="live.telemetryReceivedAtMs">
      <template v-if="showManual" #takeover>
        <ManualTakeover :locked="locked" :status="live.status" :sensor-feed="live.sensorFeed"
          @active="emit('active', $event)" @steering="manualSteering = $event" />
      </template>
    </LiveDrivingViewport>
    <div v-if="!live.connected" class="waiting" data-testid="viewport-waiting">
      <strong>等待仿真引擎连接</strong>
      <p>通道状态：{{ live.wsState || '待核验' }}<span v-if="live.lastError"> · {{ live.lastError }}</span></p>
      <p class="hint">连接后此处显示真实相机画面与目标检测；配置可先在底部悬浮槽位完成，不必等连接。</p>
      <button type="button" @click="live.refresh()">立即重连</button>
    </div>
    <div class="hud-overlay"><slot name="hud" /></div>
    <slot />
    <section v-if="sensors" class="sensor-strip" data-testid="bench-sensors" aria-label="传感器小窗">
      <button type="button" class="sensor-close" data-testid="close-sensors" aria-label="收起传感器小窗"
        @click="emit('close-sensors')">收起传感器 ×</button>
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
/* 页面先为底部信息留空间，主视口填充剩余高度。悬浮层共用配置栏避让尺寸。 */
.viewport { --bench-toolbar-space: 96px; position: relative; height: 100%; min-height: 400px;
  min-width: 0; container: bench-view / inline-size; }
.viewport:fullscreen { width: 100%; height: 100dvh; background: #0e1011; }
.viewport :deep(.live-driving) { height: 100%; }
.viewport .live-driving, .point-cloud, .sensor-strip :deep(.live-sensor-card) {
  min-width: 0; min-height: 0; overflow: hidden; }
.hud-overlay { position: absolute; top: 14px; left: 16px; z-index: 5; max-width: calc(100% - 220px); }
.viewport :deep(.spectator-label) { top: 48px; left: auto; right: 14px; }
.viewport :deep(.driving-hud) { top: auto; bottom: var(--bench-toolbar-space); }
.viewport :deep(.driver-takeover-slot) { max-height: calc(100% - var(--bench-toolbar-space) - 56px); }
/* 传感器默认收起；展开为视口右下悬浮磨砂面板，覆盖一角，不在视口下方占整排 */
.sensor-strip { position: absolute; right: 14px; bottom: var(--bench-toolbar-space); z-index: 7;
  width: min(920px, calc(100% - 28px)); max-height: calc(100% - var(--bench-toolbar-space) - 78px); overflow: auto;
  display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px 18px;
  grid-auto-rows: minmax(172px, auto); padding: 30px 18px 14px; border-radius: 18px;
  background: rgb(13 18 19 / 58%); backdrop-filter: blur(18px) saturate(1.45);
  box-shadow: var(--glass-highlight), 0 24px 56px rgb(0 0 0 / 55%); }
.sensor-close { position: absolute; top: 8px; right: 16px; padding: 2px 0; border: 0; cursor: pointer;
  background: transparent; color: #cfe0d4; font-size: 12px; font-weight: 600; }
.sensor-close:hover { color: var(--aw-color-primary); }
@supports not (backdrop-filter: blur(1px)) {
  .sensor-strip { background: rgb(13 18 19 / 92%); }
}
.sensor-strip .live-sensor-panel { display: contents; }
.sensor-strip :deep(.live-sensor-card) { background: transparent; color: var(--aw-color-text-primary); }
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
.viewport :deep(.camera-modes) { background: transparent; border: 0; padding: 0; gap: 12px; text-shadow: 0 1px 8px rgb(0 0 0 / 80%); }
.viewport :deep(.camera-modes button) { color: #e6ece8; }
.viewport :deep(.camera-modes button[aria-pressed=true]) { background: transparent; color: var(--aw-color-primary); font-weight: 700; }
.viewport :deep(.retained-image) { background: rgb(13 17 19 / 88%); color: #eed4a1; bottom: var(--bench-toolbar-space); left: auto; right: 14px; }
.viewport :deep(.live-driving) { background: radial-gradient(ellipse at center, rgb(38 54 47 / 55%), rgb(13 17 18 / 30%) 82%); }
.viewport :deep(.camera-symbol) { color: var(--aw-color-primary); }
.viewport :deep(.camera-empty) { color: var(--aw-color-text-secondary); }
/* 未连接等待层已给出状态文案，内层空态不再重复透出 */
.viewport:has(.waiting) :deep(.camera-empty) { visibility: hidden; }
.waiting { position: absolute; inset: 0;
  display: grid; place-content: center; gap: 8px; text-align: center;
  padding: 20px 20px calc(var(--bench-toolbar-space) + 16px);
  background: radial-gradient(ellipse at center, rgb(53 208 127 / 10%), transparent 62%); }
.waiting strong { font-size: 17px; letter-spacing: .04em; }
.waiting p { position: static; background: none; padding: 0; color: var(--bench-muted); font-size: 12px; }
.waiting dl { display: flex; gap: 10px; justify-content: center; flex-wrap: wrap; margin: 4px 0; }
.waiting dl div { border-radius: 12px; padding: 7px 16px; background: rgb(255 255 255 / 7%); box-shadow: var(--glass-highlight); }
.waiting dt { font: 10px var(--bench-mono); letter-spacing: .12em; color: var(--bench-faint); }
.waiting dd { margin: 2px 0 0; font-size: 13px; font-weight: 600; }
.waiting button { justify-self: center; padding: 4px 2px; border: 0; cursor: pointer; background: transparent; color: var(--aw-color-primary); font-size: 12.5px; font-weight: 650; }
.waiting button:hover { text-decoration: underline; text-underline-offset: 4px; }
p { position: absolute; top: 45px; right: 10px; background: #101314; padding: 8px; color: #ffce8a; }
@container bench-view (max-width: 1100px) {
  .viewport :deep(> *) { --bench-toolbar-space: 124px; }
}
@container bench-view (max-width: 640px) {
  .viewport :deep(> *) { --bench-toolbar-space: 192px; }
}
@container bench-view (max-width: 360px) {
  .viewport :deep(> *) { --bench-toolbar-space: 296px; }
}
@media (max-width: 600px) {
  .viewport { min-height: 560px; }
  .hud-overlay { max-width: calc(100% - 32px); }
}
@container (max-width: 960px) { .sensor-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@container (max-width: 510px) {
  .sensor-strip { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 850px), (max-height: 600px) {
  .viewport :deep(.steering-instrument) { display: none; }
}
</style>
