<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useLiveEngineStore } from '../stores/liveEngine'
import LiveConnectionBadge from '../components/LiveConnectionBadge.vue'
import LiveDrivingViewport from '../components/LiveDrivingViewport.vue'
import LiveLidarViewport from '../components/LiveLidarViewport.vue'
import LiveSensorPanel from '../components/LiveSensorPanel.vue'
import LiveCarlaControls from '../components/LiveCarlaControls.vue'
import ManualTakeover from '../components/ManualTakeover.vue'
import type { ManualSteeringDisplay } from '../services/keyboardDriving'
import { controlSections, type ControlSection } from '../models/controlSections'
const props = defineProps<{ showControls?: boolean }>()
const live = useLiveEngineStore()
const { status, telemetry, sensorFeed, vehicleStatus, connected, statusReceivedAtMs, telemetryReceivedAtMs, vehicleReceivedAtMs, actors, actorEgo } = storeToRefs(live)
const sensorsOpen = ref(true)
const controlsOpen = ref(false), controlsMounted = ref(false)
const section = ref<ControlSection>('driving')
// Opening a legacy control bookmark only reveals the existing panel. It never
// dispatches a command or acquires a second engine subscription.
watch(() => props.showControls, open => {
  if (open) {
    section.value = 'driving'
    controlsMounted.value = true
    controlsOpen.value = true
  }
}, { immediate: true })
const takeoverActive = ref(false), takeoverBlocked = ref(false), manualSteering = ref<ManualSteeringDisplay | null>(null)
function toggleControls(next: ControlSection) {
  controlsMounted.value = true
  controlsOpen.value = next !== section.value || !controlsOpen.value
  section.value = next
}
onMounted(() => live.acquire())
onBeforeUnmount(() => live.release())
</script>
<template>
  <div class="live-workstation" data-testid="live-workstation">
    <header class="live-topbar">
      <div class="live-title"><RouterLink to="/" class="return-link" aria-label="返回仿真工作台">‹ 仿真工作台</RouterLink><strong>仿真工作站</strong></div>
      <nav class="live-page-links" aria-label="仿真功能">
        <button v-for="item in controlSections" :key="item.id" type="button"
          :data-testid="item.id === 'driving' ? 'live-controls-toggle' : 'live-config-' + item.id"
          :aria-expanded="controlsOpen && section === item.id" aria-controls="live-carla-control-panel"
          @click="toggleControls(item.id)">{{ item.label }}</button>
        <RouterLink to="/scenarios">场景库</RouterLink><RouterLink to="/scenario-editor">场景编辑</RouterLink>
      </nav>
      <LiveConnectionBadge :status="status" :sensor-feed="sensorFeed" :received-at-ms="statusReceivedAtMs" :channel-connected="live.wsState === 'open'" />
    </header>
    <div class="live-content" :class="{ 'controls-open': controlsOpen }">
    <main class="live-main">
    <div class="live-viewports">
      <LiveDrivingViewport :status="vehicleStatus || status" :telemetry="telemetry" :sensor-feed="sensorFeed" :connected="connected"
        :status-received-at-ms="vehicleReceivedAtMs || statusReceivedAtMs" :telemetry-received-at-ms="telemetryReceivedAtMs" :manual-steering="manualSteering">
        <template #takeover><ManualTakeover :status="status" :sensor-feed="sensorFeed" :locked="takeoverBlocked"
          @active="takeoverActive = $event" @steering="manualSteering = $event" /></template>
      </LiveDrivingViewport>
      <LiveLidarViewport :connected="connected" :actors="actors" :ego="vehicleStatus?.ego || status?.ego || null" :actor-ego="actorEgo"
        :current-map="status?.current_map || ''" :world-id="sensorFeed?.session?.world_id ?? status?.sensor_session?.world_id ?? status?.connection_health?.world_id ?? null"
        :camera-geometry="status?.camera_geometry || null" />
    </div>
    <div class="sensors-toolbar"><strong>传感器数据</strong><span>真实会话数据 · 延迟每3秒更新</span><button type="button" :aria-expanded="sensorsOpen" @click="sensorsOpen = !sensorsOpen">{{ sensorsOpen ? '收起' : '展开' }}</button></div>
    <LiveSensorPanel v-if="sensorsOpen" :status="status" :telemetry="telemetry" :sensor-feed="sensorFeed" :connected="connected"
      :status-received-at-ms="statusReceivedAtMs" :telemetry-received-at-ms="telemetryReceivedAtMs" />
    </main>
    <aside v-if="controlsMounted" v-show="controlsOpen" id="live-carla-control-panel" class="carla-control-panel" aria-label="CARLA运行控制" data-testid="live-controls-drawer">
      <header class="controls-heading"><strong>{{ controlSections.find(item => item.id === section)?.label }}</strong><button type="button" data-testid="live-controls-close" @click="controlsOpen = false">收起控制面板</button></header>
      <div class="controls-body"><LiveCarlaControls compact :section="section" :visible="controlsOpen"
        :takeover-active="takeoverActive" @takeover-blocked="takeoverBlocked = $event" /></div>
    </aside>
    </div>
  </div>
</template>
<style scoped>
.live-workstation { height: 100%; display: flex; flex-direction: column; min-height: 0;
  background: #0e1011; color: #e9edeb; font: 13px/1.55 "Noto Sans SC", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif; }
.live-topbar { height: 46px; flex: none; display: flex; align-items: center; gap: 20px; padding: 0 14px;
  border-bottom: 1px solid rgb(255 255 255 / 15%); background: #121516; }
.live-title { display: flex; align-items: center; gap: 16px; }
.live-title strong { font-size: 14px; letter-spacing: .06em; }
.return-link { font-size: 12px; color: #8b958f; text-decoration: none; }
.live-page-links { display: flex; align-items: center; gap: 4px; margin-right: auto; }
.live-page-links a, .live-page-links button { color: #a7b0aa; text-decoration: none; font-size: 12.5px;
  padding: 5px 11px; border-radius: 4px; border: 1px solid transparent; }
.live-page-links button { background: transparent; font-family: inherit; cursor: pointer; }
.live-page-links a:hover, .live-page-links button:hover, .return-link:hover { color: #e9edeb; background: #1d2224; }
.live-page-links button[aria-expanded="true"] { color: #8fe6b6; background: rgb(53 208 127 / 12%);
  border-color: rgb(53 208 127 / 45%); font-weight: 600; }
.live-content { display: grid; grid-template-columns: minmax(0,1fr); flex: 1; min-height: 0; overflow: hidden; }
.live-content.controls-open { grid-template-columns: minmax(0,1fr) 440px; }
.live-main { min-width: 0; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
.carla-control-panel { min-width: 0; min-height: 0; overflow: hidden; display: flex; flex-direction: column;
  border-left: 1px solid rgb(255 255 255 / 15%); background: #14181a; }
.controls-heading { display: flex; align-items: center; justify-content: space-between; flex: none; min-height: 42px;
  padding: 0 12px; gap: 12px; border-bottom: 1px solid rgb(255 255 255 / 8%); font-size: 13px; }
.controls-heading strong { letter-spacing: .06em; }
.controls-heading button { border: 1px solid rgb(255 255 255 / 15%); border-radius: 4px; background: #1d2124;
  color: #a7b0aa; padding: 4px 9px; font-family: inherit; font-size: 12px; cursor: pointer; }
.controls-heading button:hover { color: #8fe6b6; border-color: rgb(53 208 127 / 50%); }
.controls-body { padding: 12px; min-height: 0; overflow-y: auto; overscroll-behavior: contain; }
.live-viewports { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0,55fr) minmax(0,45fr); overflow: hidden; }
.live-viewports > * { min-width: 0; min-height: 0; }
.live-viewports > :first-child { border-right: 1px solid rgb(255 255 255 / 15%); }
.sensors-toolbar { display: flex; align-items: center; gap: 16px; padding: 6px 12px; height: 32px; box-sizing: border-box;
  border-top: 1px solid rgb(255 255 255 / 15%); border-bottom: 1px solid rgb(255 255 255 / 8%);
  flex: none; font-size: 11.5px; background: #121516; }
.sensors-toolbar strong { color: #35d07f; font-weight: 700; letter-spacing: .1em; }
.sensors-toolbar span { color: #8b958f; font-variant-numeric: tabular-nums; }
.sensors-toolbar button { margin-left: auto; border: 0; color: #a7b0aa; background: transparent; cursor: pointer; font-size: 12px; }
.sensors-toolbar button:hover { color: #8fe6b6; }
@media (max-width: 1200px) { .live-content.controls-open { grid-template-columns: minmax(0,1fr) 360px; } }
@media (max-width: 1000px) {
  .live-topbar { gap: 10px; padding: 0 10px; }
  .live-page-links { gap: 2px; overflow-x: auto; }
  .live-page-links a, .live-page-links button { padding: 5px 7px; white-space: nowrap; }
  .live-title { gap: 9px; }
  .live-viewports { grid-template-columns: minmax(0,1fr); grid-template-rows: minmax(0,55fr) minmax(0,45fr); }
  .live-viewports > :first-child { border-right: 0; border-bottom: 1px solid rgb(255 255 255 / 15%); }
}
@media (prefers-reduced-motion: reduce) {
  .live-workstation *, .live-workstation *::before, .live-workstation *::after {
    animation-duration: .01ms !important; animation-iteration-count: 1 !important;
    transition-duration: .01ms !important; scroll-behavior: auto !important; }
}
</style>
