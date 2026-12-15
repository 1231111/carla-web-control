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
.live-workstation { height: 100%; display: flex; flex-direction: column; min-height: 0; background: #0b1120; color: #f8fafc; }
.live-topbar { height: 48px; flex: none; display: flex; align-items: center; gap: 22px; padding: 0 16px; border-bottom: 1px solid #334155; background: #111827; }
.live-title { display: flex; align-items: center; gap: 18px; }.live-title strong { font-size: 14px; }.return-link { font-size: 12px; color: #94a3b8; text-decoration: none; }
.live-page-links { display: flex; align-items: center; gap: 20px; margin-right: auto; }.live-page-links a,.live-page-links button { color: #94a3b8; text-decoration: none; font-size: 12px; }.live-page-links button { border: 0; background: transparent; font-family: inherit; cursor: pointer; padding: 0; }.live-page-links a:hover,.live-page-links button:hover,.return-link:hover { color: #f8fafc; }.live-page-links button[aria-expanded="true"] { color: #38bdf8; }
.live-content { display: grid; grid-template-columns: minmax(0,1fr); flex: 1; min-height: 0; overflow: hidden; }.live-content.controls-open { grid-template-columns: minmax(0,1fr) 440px; }.live-main { min-width: 0; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }.carla-control-panel { min-width: 0; min-height: 0; overflow: hidden; display: flex; flex-direction: column; border-left: 1px solid #334155; background: #111827; }.controls-heading { display: flex; align-items: center; justify-content: space-between; flex: none; min-height: 42px; padding: 0 12px; gap: 12px; border-bottom: 1px solid #334155; font-size: 13px; }.controls-heading button { border: 1px solid #334155; border-radius: 4px; background: #1e293b; color: #94a3b8; padding: 4px 8px; font-family: inherit; cursor: pointer; }.controls-body { padding: 12px; min-height: 0; overflow-y: auto; overscroll-behavior: contain; }
.live-viewports { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0,55fr) minmax(0,45fr); overflow: hidden; }
.live-viewports > * { min-width: 0; min-height: 0; }.live-viewports > :first-child { border-right: 1px solid #334155; }
.sensors-toolbar { display: flex; align-items: center; gap: 16px; padding: 7px 12px; height: 32px; box-sizing: border-box; border-top: 1px solid #334155; border-bottom: 1px solid #334155; flex: none; font-size: 11px; }.sensors-toolbar strong { color: #38bdf8; font-weight: 600; }.sensors-toolbar span { color: #94a3b8; }.sensors-toolbar button { margin-left: auto; border: 0; color: #94a3b8; background: transparent; cursor: pointer; }
@media(max-width: 1200px) { .live-content.controls-open { grid-template-columns: minmax(0,1fr) 360px; } }
@media(max-width: 1000px) { .live-topbar { gap: 12px; }.live-page-links { gap: 10px; }.live-title { gap: 10px; } }
</style>
