<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, shallowRef, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { AwButton, AwPanel } from '../../../shared/components'
import LiveConnectionBadge from './LiveConnectionBadge.vue'
import EngineGatewayPanel from './EngineGatewayPanel.vue'
import CarlaRunPanel from './CarlaRunPanel.vue'
import CarlaRuntimePanel from './CarlaRuntimePanel.vue'
import CarlaCameraStream from './CarlaCameraStream.vue'
import CarlaVersionPanel from './CarlaVersionPanel.vue'
import BrakeAlgorithmPanel from './BrakeAlgorithmPanel.vue'
import CarlaTrafficPanel from './CarlaTrafficPanel.vue'
import CarlaSceneImportPanel from './CarlaSceneImportPanel.vue'
import type { ControlSection } from '../models/controlSections'
import type { Algorithm, NativeScenarioCapture } from '../../../api'
import { useLiveEngineStore } from '../stores/liveEngine'
import { liveEngineApi, liveSourceKey } from '../services/liveEngine'
const props = withDefaults(defineProps<{ compact?: boolean; section?: ControlSection; visible?: boolean; takeoverActive?: boolean }>(), { compact: false, section: 'driving', visible: true })
const emit = defineEmits<{ takeoverBlocked: [value: boolean] }>()
const visited = reactive(new Set<ControlSection>())
watch(() => props.section, value => visited.add(value), { immediate: true })
const savedAlgorithm = shallowRef<Algorithm | null>(null)
const importedScene = shallowRef<NativeScenarioCapture | null>(null)
const live = useLiveEngineStore()
const { status, vehicleStatus, sensorFeed, connected, statusReceivedAtMs } = storeToRefs(live)
const busy = ref(false), error = ref(''), result = ref('')
const runOwnsWorld = ref(false)
const switchingVersion = ref(false)
const loadingMap = ref(false)
let disposed = false, generation = 0, controller: AbortController | null = null
let spawnController: AbortController | null = null
const worldId = computed(() => sensorFeed.value?.session?.world_id ?? status.value?.sensor_session?.world_id
  ?? status.value?.world_id ?? status.value?.camera_geometry?.world_id ?? null)
watch(worldId, (current, previous) => {
  if (current != null && previous != null && current !== previous) spawnController?.abort()
}, { flush: 'sync' })
watch(() => `${live.sourceGeneration}:${status.value?.connected}:${liveSourceKey(status.value)}`, () => {
  generation++; controller?.abort(); result.value = ''
}, { flush: 'sync' })
const ego = computed(() => vehicleStatus.value?.ego ?? status.value?.ego)
const blocked = computed(() => busy.value || runOwnsWorld.value || loadingMap.value || !connected.value || !ego.value)
const emergency = computed(() => status.value?.safety?.emergency_stop === true)
const emptyWorld = computed(() => connected.value && status.value?.ego === null && !ego.value)
const safetyReason = computed(() => String(status.value?.safety?.reason || '').trim())
// 引擎门禁的拒写原因目前是英文；这里是唯一面向用户的面板，就地翻成中文，
// 避免把 "Safety stop requires an explicit reset" 原样丢给操作员。
const gateMessages: [RegExp, string][] = [
  [/Safety stop requires an explicit reset/i, '安全停车锁未解除：先点「解除安全停车并恢复行驶」，再发送控制'],
  [/Safety stop blocks ordinary legacy control/i, '安全停车锁未解除：手动控制已被拒绝，请先解除安全停车'],
  [/Safety stop blocks further execution writes/i, '安全停车锁未解除：Run 执行被拒绝，请先解除安全停车'],
  [/Safety stop blocks legacy writes/i, '安全停车锁未解除：写入已被拒绝，请先解除安全停车'],
  [/Safety stop requires explicit reconciliation before execution/i, '安全停车锁未解除：需先解除安全停车再对账执行'],
]
const clean = (value: string) => gateMessages.reduce((text, [pattern, text_]) => text.replace(pattern, text_),
  String(value).replace(/carla/gi, '仿真引擎'))
const keyboardBusy = computed(() => props.takeoverActive === true)
watch(() => busy.value || runOwnsWorld.value || switchingVersion.value || loadingMap.value,
  locked => emit('takeoverBlocked', locked), { immediate: true })
async function createEgo() {
  const observed = status.value
  if (!emptyWorld.value || !observed || busy.value || switchingVersion.value || loadingMap.value || runOwnsWorld.value || emergency.value) return
  busy.value = true; error.value = ''; result.value = ''
  const owned = new AbortController()
  // The new ego and camera can appear on the WebSocket before the spawn POST returns.
  spawnController = owned
  const world = worldId.value
  try {
    const id = await liveEngineApi.createEgoIfEmpty(observed, world, owned.signal)
    if (!disposed && !owned.signal.aborted && (world == null || world === worldId.value))
      result.value = `已创建自车 #${id}，自动驾驶已关闭。`
  } catch (cause) {
    if (!disposed && !owned.signal.aborted) error.value = clean(cause instanceof Error ? cause.message : String(cause))
  } finally {
    if (spawnController === owned) spawnController = null
    if (!disposed) { busy.value = false; await live.refresh() }
  }
}
async function execute(action: 'autopilot' | 'disable' | 'brake' | 'reset') {
  if (blocked.value || keyboardBusy.value) return
  busy.value = true; error.value = ''; result.value = ''
  const source = status.value, version = generation, owned = new AbortController()
  controller = owned
  try {
    if (action === 'reset') await liveEngineApi.resetSafety(source, owned.signal)
    else if (action === 'autopilot' || action === 'disable') await liveEngineApi.setAutopilot(action === 'autopilot', source, owned.signal)
    else await liveEngineApi.manualControl({ throttle: 0, steer: 0, brake: 1, reverse: false, hand_brake: false }, source, owned.signal)
    if (disposed || generation !== version) return
    result.value = action === 'reset' ? '安全停车锁已解除，车辆保持原位；可重新发送油门或倒车指令。'
      : action === 'autopilot' ? '引擎已接受自动驾驶指令，请以真实车辆状态确认运动。'
      : action === 'disable' ? '引擎已接受关闭自动驾驶指令。' : '引擎已接受制动指令。'
    await live.refresh()
  } catch (cause) { if (!disposed && generation === version) error.value = clean(cause instanceof Error ? cause.message : String(cause)) }
  finally { if (controller === owned) controller = null; if (!disposed) busy.value = false }
}
onBeforeUnmount(() => { disposed = true; generation++; controller?.abort(); spawnController?.abort() })
</script>
<template>
    <div class="live-control" :class="{ compact: props.compact }" data-testid="live-carla-controls">
      <div v-if="visited.has('version')" v-show="section === 'version'"><CarlaVersionPanel
        :active="visible && section === 'version'" :run-locked="runOwnsWorld" :control-busy="busy || keyboardBusy || loadingMap"
        @switching="switchingVersion = $event" /></div>
      <p v-if="switchingVersion && section !== 'version'" class="notice">正在切换 CARLA 引擎，请在「引擎版本」中查看进度。</p>
      <div class="existing-controls" :inert="switchingVersion">
      <div v-if="visited.has('braking')" v-show="section === 'braking'"><BrakeAlgorithmPanel
        :source-key="liveSourceKey(status)" :ownership="runOwnsWorld" @saved="savedAlgorithm = $event" /></div>
      <div v-for="mode in (['traffic','pedestrians'] as const).filter(value => visited.has(value))"
        :key="mode" v-show="section === mode" :data-section="mode">
        <CarlaTrafficPanel :mode="mode" :status="status" :locked="busy || runOwnsWorld || loadingMap"
          :sensor-feed="sensorFeed" :status-received-at-ms="statusReceivedAtMs" @changed="live.refresh" />
      </div>
      <div v-if="visited.has('import')" v-show="section === 'import'"><CarlaSceneImportPanel
        :locked="busy || runOwnsWorld || keyboardBusy || switchingVersion || emergency" :world-id="worldId"
        @imported="importedScene = $event" @loading-map="loadingMap = $event" @changed="live.refresh" /></div>
      <div v-show="section === 'driving'" class="driving-controls" :inert="loadingMap">
      <div class="overview"><LiveConnectionBadge :status="status" :sensor-feed="sensorFeed" :received-at-ms="statusReceivedAtMs" :channel-connected="live.wsState === 'open'" /><AwButton :disabled="busy" @click="live.refresh">刷新状态</AwButton></div>
      <p v-if="!connected" class="notice">等待现有真实引擎会话。连接尚未确认时控制不可用，页面不会自动切换到演示引擎。</p>
      <div v-if="emptyWorld" class="actions">
        <span class="hint">当前地图没有自车。创建后可查看车载相机和已启用的传感器。</span>
        <AwButton variant="primary" :disabled="busy || runOwnsWorld || switchingVersion || loadingMap || emergency" data-testid="live-create-ego" @click="createEgo">创建自车并挂载传感器</AwButton>
      </div>
      <p v-if="error" class="error" role="alert">{{ error }}</p><p v-if="result" class="notice" role="status">{{ result }}</p>
      <CarlaRuntimePanel :status="status" :locked="busy || runOwnsWorld || keyboardBusy" @changed="live.refresh" />
      <CarlaCameraStream :status="status" :locked="busy || runOwnsWorld || switchingVersion || keyboardBusy" @changed="live.refresh" />
      <CarlaRunPanel :status="status" :sensor-feed="sensorFeed" :status-received-at-ms="statusReceivedAtMs"
        :configured-algorithm="savedAlgorithm" :imported-scene="importedScene" @ownership="runOwnsWorld = $event" />
      <p v-if="runOwnsWorld" class="notice" data-testid="manual-lease-blocked">统一Run已持有或正在核验世界控制权，旧手动控制已禁用。</p>
      <div class="control-grid">
        <AwPanel title="当前真实会话">
          <dl><dt>地图</dt><dd>{{ status?.current_map || '—' }}</dd><dt>车辆 Actor</dt><dd>{{ ego?.id ?? '—' }}</dd><dt>相机</dt><dd>{{ status?.camera_geometry?.camera_id ?? '—' }}</dd><dt>速度</dt><dd>{{ typeof ego?.speed_mps === 'number' ? (ego.speed_mps * 3.6).toFixed(1) + ' km/h' : '—' }}</dd><dt>引擎自动驾驶</dt><dd>{{ status ? status.autopilot_enabled ? '已开启' : '未开启' : '—' }}</dd><dt>外部AI控制</dt><dd>{{ status?.ai_loop?.enabled ? '已开启 · 以运行反馈核验' : '未开启' }}</dd></dl>
          <p class="hint">车辆不动时，检查是否开启自动驾驶或发送了非零油门。世界运行与车辆行驶是两个状态。</p>
        </AwPanel>
        <AwPanel title="引擎自动驾驶">
          <p>使用现有引擎交通管理器控制当前车辆，沿道路行驶。此功能不代表外部AI算法已接入。</p>
          <div class="actions"><AwButton variant="primary" :disabled="blocked || emergency || keyboardBusy" :loading="busy" data-testid="live-autopilot-start" @click="execute('autopilot')">开始自动行驶</AwButton><AwButton :disabled="blocked || keyboardBusy" data-testid="live-autopilot-disable" @click="execute('disable')">关闭自动驾驶</AwButton><AwButton variant="danger" :disabled="blocked || keyboardBusy" data-testid="live-brake" @click="execute('brake')">制动车辆</AwButton></div>
          <div v-if="emergency" class="emergency" role="alert">
            <span v-if="status?.safety?.manual_takeover_allowed === true">碰撞停车已触发。可在驾驶画面开启人工接管；自动驾驶和 Run 仍锁定。</span>
            <span v-else>安全停车已触发{{ safetyReason ? '：' + safetyReason : '' }}。锁未解除前，油门、倒车与自动驾驶都会被引擎拒绝。</span>
            <AwButton variant="warning" :disabled="blocked || keyboardBusy" data-testid="live-safety-reset" @click="execute('reset')">解除安全停车并恢复行驶</AwButton>
          </div>
          <p class="hint">关闭自动驾驶只解除交通管理器；制动车辆会明确发送油门0、制动1。解除安全停车只清锁并回到中性控制，不销毁车辆。</p>
        </AwPanel>
      </div>
      <EngineGatewayPanel :status="status" :sensor-feed="sensorFeed" :status-received-at-ms="statusReceivedAtMs" />
      </div>
      </div>
    </div>
</template>
<style scoped>
.existing-controls { display: contents; }
.driving-controls { display: flex; flex-direction: column; gap: inherit; min-width: 0; }
.live-control { display: flex; flex-direction: column; gap: 18px; }.overview,.actions { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }.overview a,.actions a { color: var(--aw-color-primary); font-size: 13px; text-decoration: none; }
.emergency { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 8px; color: var(--aw-color-danger); font-size: 13px; line-height: 1.7; }
.control-grid { display: grid; grid-template-columns: minmax(0,1fr) minmax(0,1fr); gap: 18px; }dl { display: grid; grid-template-columns: 130px minmax(0,1fr); gap: 13px; font-size: 13px; }dt { color: var(--aw-color-text-secondary); }dd { margin: 0; overflow-wrap: anywhere; }
p { font-size: 13px; line-height: 1.8; }.hint { font-size: 12px; color: var(--aw-color-text-secondary); }.notice { font-size: 13px; color: var(--aw-color-info); }.error { color: var(--aw-color-danger); font-size: 13px; }.manual-grid { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 48px; padding: 14px 12px; font-size: 13px; }
@media(max-width: 1000px) { .control-grid { grid-template-columns: 1fr; }.manual-grid { gap: 24px; } }
.compact { gap: 12px; }.compact .control-grid,.compact .manual-grid { grid-template-columns: minmax(0,1fr); gap: 14px; }.compact .manual-grid { padding: 6px 10px; }.compact dl { grid-template-columns: 95px minmax(0,1fr); }.compact :deep(.aw-panel-body) { padding: 12px; }.compact :deep(.run-panel dl) { grid-template-columns: 100px minmax(0,1fr); }.compact :deep(.run-panel .actions),.compact :deep(.run-panel .setup) { gap: 8px; }.compact :deep(.run-panel .setup > *) { min-width: 0; max-width: 100%; }.compact :deep(.aw-button) { white-space: normal; }
</style>
