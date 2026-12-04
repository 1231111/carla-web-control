<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, shallowRef, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { AwButton, AwPanel, AwSlider } from '../../../shared/components'
import LiveConnectionBadge from './LiveConnectionBadge.vue'
import EngineGatewayPanel from './EngineGatewayPanel.vue'
import CarlaRunPanel from './CarlaRunPanel.vue'
import CarlaRuntimePanel from './CarlaRuntimePanel.vue'
import BrakeAlgorithmPanel from './BrakeAlgorithmPanel.vue'
import CarlaTrafficPanel from './CarlaTrafficPanel.vue'
import CarlaSceneImportPanel from './CarlaSceneImportPanel.vue'
import type { ControlSection } from '../models/controlSections'
import type { Algorithm, NativeScenarioCapture } from '../../../api'
import { useLiveEngineStore } from '../stores/liveEngine'
import { liveEngineApi, liveSourceKey } from '../services/liveEngine'
const props = withDefaults(defineProps<{ compact?: boolean; section?: ControlSection }>(), { compact: false, section: 'driving' })
const visited = reactive(new Set<ControlSection>())
watch(() => props.section, value => visited.add(value), { immediate: true })
const savedAlgorithm = shallowRef<Algorithm | null>(null)
const importedScene = shallowRef<NativeScenarioCapture | null>(null)
const live = useLiveEngineStore()
const { status, vehicleStatus, sensorFeed, connected, statusReceivedAtMs } = storeToRefs(live)
const throttle = ref(0), steer = ref(0), brake = ref(0), busy = ref(false), error = ref(''), result = ref('')
const runOwnsWorld = ref(false)
let disposed = false, generation = 0, controller: AbortController | null = null
watch(() => `${live.sourceGeneration}:${status.value?.connected}:${liveSourceKey(status.value)}`, () => {
  generation++; controller?.abort(); result.value = ''
}, { flush: 'sync' })
const ego = computed(() => vehicleStatus.value?.ego ?? status.value?.ego)
const blocked = computed(() => busy.value || runOwnsWorld.value || !connected.value || !ego.value)
const emergency = computed(() => status.value?.safety?.emergency_stop === true)
const clean = (value: string) => value.replace(/carla/gi, '仿真引擎')
async function execute(action: 'autopilot' | 'disable' | 'manual' | 'brake') {
  if (blocked.value) return
  busy.value = true; error.value = ''; result.value = ''
  const source = status.value, version = generation, owned = new AbortController()
  controller = owned
  try {
    if (action === 'autopilot' || action === 'disable') await liveEngineApi.setAutopilot(action === 'autopilot', source, owned.signal)
    else await liveEngineApi.manualControl(action === 'brake'
      ? { throttle: 0, steer: 0, brake: 1, reverse: false, hand_brake: false }
      : { throttle: throttle.value, steer: steer.value, brake: brake.value, reverse: false, hand_brake: false }, source, owned.signal)
    if (disposed || generation !== version) return
    result.value = action === 'autopilot' ? '引擎已接受自动驾驶指令，请以真实车辆状态确认运动。'
      : action === 'disable' ? '引擎已接受关闭自动驾驶指令。' : action === 'brake' ? '引擎已接受制动指令。' : '引擎已接受手动控制指令。'
    await live.refresh()
  } catch (cause) { if (!disposed && generation === version) error.value = clean(cause instanceof Error ? cause.message : String(cause)) }
  finally { if (controller === owned) controller = null; if (!disposed) busy.value = false }
}
onBeforeUnmount(() => { disposed = true; generation++; controller?.abort() })
</script>
<template>
    <div class="live-control" :class="{ compact: props.compact }" data-testid="live-carla-controls">
      <div v-if="visited.has('braking')" v-show="section === 'braking'"><BrakeAlgorithmPanel
        :source-key="liveSourceKey(status)" :ownership="runOwnsWorld" @saved="savedAlgorithm = $event" /></div>
      <div v-for="mode in (['traffic','pedestrians'] as const).filter(value => visited.has(value))"
        :key="mode" v-show="section === mode" :data-section="mode">
        <CarlaTrafficPanel :mode="mode" :status="status" :locked="busy || runOwnsWorld"
          :sensor-feed="sensorFeed" :status-received-at-ms="statusReceivedAtMs" @changed="live.refresh" />
      </div>
      <div v-if="visited.has('import')" v-show="section === 'import'"><CarlaSceneImportPanel @imported="importedScene = $event" /></div>
      <div v-show="section === 'driving'" class="driving-controls">
      <div class="overview"><LiveConnectionBadge :status="status" :sensor-feed="sensorFeed" :received-at-ms="statusReceivedAtMs" :channel-connected="live.wsState === 'open'" /><AwButton :disabled="busy" @click="live.refresh">刷新状态</AwButton></div>
      <p v-if="!connected" class="notice">等待现有真实引擎会话。连接尚未确认时控制不可用，页面不会自动切换到演示引擎。</p>
      <p v-if="error" class="error" role="alert">{{ error }}</p><p v-if="result" class="notice" role="status">{{ result }}</p>
      <CarlaRuntimePanel :status="status" :locked="busy || runOwnsWorld" @changed="live.refresh" />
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
          <div class="actions"><AwButton variant="primary" :disabled="blocked || emergency" :loading="busy" data-testid="live-autopilot-start" @click="execute('autopilot')">开始自动行驶</AwButton><AwButton :disabled="blocked" data-testid="live-autopilot-disable" @click="execute('disable')">关闭自动驾驶</AwButton><AwButton variant="danger" :disabled="blocked" data-testid="live-brake" @click="execute('brake')">制动车辆</AwButton></div>
          <p v-if="emergency" class="error">当前安全停车已触发，请按现有引擎安全流程处理。</p>
          <p class="hint">关闭自动驾驶只解除交通管理器；制动车辆会明确发送油门0、制动1。</p>
        </AwPanel>
      </div>
      <AwPanel title="手动控制">
        <div class="manual-grid"><label>油门 {{ throttle.toFixed(2) }}<AwSlider v-model="throttle" :min="0" :max="1" :step="0.05" aria-label="真实车辆油门" /></label><label>转向 {{ steer.toFixed(2) }}<AwSlider v-model="steer" :min="-1" :max="1" :step="0.05" aria-label="真实车辆转向" /></label><label>制动 {{ brake.toFixed(2) }}<AwSlider v-model="brake" :min="0" :max="1" :step="0.05" aria-label="真实车辆制动" /></label></div>
        <AwButton variant="primary" :disabled="blocked || emergency" :loading="busy" data-testid="live-manual-send" @click="execute('manual')">发送到当前车辆</AwButton><p class="hint">滑动参数不发送控制，点击后才执行；手动控制会退出引擎自动驾驶。</p>
      </AwPanel>
      <EngineGatewayPanel :status="status" :sensor-feed="sensorFeed" :status-received-at-ms="statusReceivedAtMs" />
      </div>
    </div>
</template>
<style scoped>
.driving-controls { display: flex; flex-direction: column; gap: inherit; min-width: 0; }
.live-control { display: flex; flex-direction: column; gap: 18px; }.overview,.actions { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }.overview a,.actions a { color: var(--aw-color-primary); font-size: 13px; text-decoration: none; }
.control-grid { display: grid; grid-template-columns: minmax(0,1fr) minmax(0,1fr); gap: 18px; }dl { display: grid; grid-template-columns: 130px minmax(0,1fr); gap: 13px; font-size: 13px; }dt { color: var(--aw-color-text-secondary); }dd { margin: 0; overflow-wrap: anywhere; }
p { font-size: 13px; line-height: 1.8; }.hint { font-size: 12px; color: var(--aw-color-text-secondary); }.notice { font-size: 13px; color: var(--aw-color-info); }.error { color: var(--aw-color-danger); font-size: 13px; }.manual-grid { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 48px; padding: 14px 12px; font-size: 13px; }
@media(max-width: 1000px) { .control-grid { grid-template-columns: 1fr; }.manual-grid { gap: 24px; } }
.compact { gap: 12px; }.compact .control-grid,.compact .manual-grid { grid-template-columns: minmax(0,1fr); gap: 14px; }.compact .manual-grid { padding: 6px 10px; }.compact dl { grid-template-columns: 95px minmax(0,1fr); }.compact :deep(.aw-panel-body) { padding: 12px; }.compact :deep(.run-panel dl) { grid-template-columns: 100px minmax(0,1fr); }.compact :deep(.run-panel .actions),.compact :deep(.run-panel .setup) { gap: 8px; }.compact :deep(.run-panel .setup > *) { min-width: 0; max-width: 100%; }.compact :deep(.aw-button) { white-space: normal; }
</style>
