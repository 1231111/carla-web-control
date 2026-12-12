<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import type { LiveObject } from '../models/merge'
import { useManualDriving, type CalibratedWheel, type ManualSteeringDisplay } from '../services/keyboardDriving'
import WheelCalibrationPanel from './WheelCalibrationPanel.vue'
import ManualTrafficReview from './ManualTrafficReview.vue'

const props = defineProps<{ status: LiveObject | null; sensorFeed?: LiveObject | null; locked?: boolean }>()
const emit = defineEmits<{ active: [value: boolean]; steering: [value: ManualSteeringDisplay | null] }>()
const mode = ref<'keyboard' | 'wheel'>('keyboard')
const keyHints = [
  { action: 'forward', keys: 'W↑', label: '前进' },
  { action: 'reverse', keys: 'S↓', label: '倒车' },
  { action: 'left', keys: 'A←', label: '左转' },
  { action: 'right', keys: 'D→', label: '右转' },
  { action: 'brake', keys: '空格', label: '制动' },
]
const calibration = shallowRef<CalibratedWheel | null>(null)
const wheel = computed(() => mode.value === 'wheel' ? calibration.value : null)
const settingsOpen = ref(false), error = ref('')
const focusArea = ref<HTMLElement | null>(null)
const source = computed(() => {
  const status = props.status
  if (!status) return null
  const session = props.sensorFeed?.session ?? status.sensor_session
  const world = session?.world_id ?? status.world_id ?? status.camera_geometry?.world_id
  const id = status.ego?.id, since = status.connected_at
  return typeof world === 'string' && /^\d+$/.test(world) && Number.isSafeInteger(id) && id > 0
    && (session?.ego_id === undefined || session.ego_id === id) && typeof since === 'number' && Number.isFinite(since)
    ? { world_id: world, ego_id: id, connected_at: since } : null
})
const collisionAllowsTakeover = computed(() =>
  props.status?.safety?.emergency_stop === true && props.status.safety.manual_takeover_allowed === true)
const blockedReason = computed(() => {
  if (props.status?.safety?.emergency_stop === true && !collisionAllowsTakeover.value) return '安全停车锁已触发'
  if (props.locked) return '其他引擎操作正在进行'
  if (props.status?.ai_loop?.enabled) return '外部算法正在控制车辆'
  if (props.status?.connected !== true || !source.value) return '等待当前自车连接'
  if (mode.value === 'wheel' && !wheel.value) return '请先标定方向盘'
  return ''
})
const canStart = computed(() => !blockedReason.value)
const { enabled, stopping, toggle, steeringDisplay, pressedActions, wheelReverse, wheelPedalsIdle, toggleReverse, confirmedSession } =
  useManualDriving(source, canStart, message => { error.value = message }, wheel)
const reviewSession = computed(() => {
  const current = source.value, confirmed = confirmedSession.value
  return props.status?.connected === true && current && confirmed
    && current.world_id === confirmed.source.world_id && current.ego_id === confirmed.source.ego_id
    && current.connected_at === confirmed.source.connected_at ? confirmed : null
})

watch(() => enabled.value || stopping.value, active => emit('active', active))
watch(steeringDisplay, value => emit('steering', value))

function changeTakeover() {
  error.value = ''
  toggle()
  if (enabled.value) { settingsOpen.value = false; focusArea.value?.focus() }
}

function calibrated(binding: CalibratedWheel) {
  calibration.value = binding
  error.value = ''
  settingsOpen.value = false
}

function discardDisconnectedCalibration(event: GamepadEvent) {
  if (calibration.value?.device.index !== event.gamepad.index) return
  calibration.value = null
  error.value = '方向盘已断开。重新连接后请重新标定。'
}
onMounted(() => window.addEventListener('gamepaddisconnected', discardDisconnectedCalibration))
onBeforeUnmount(() => window.removeEventListener('gamepaddisconnected', discardDisconnectedCalibration))
</script>

<template>
  <div ref="focusArea" class="manual-takeover" tabindex="-1" data-testid="manual-takeover">
    <div class="takeover-actions">
      <button type="button" class="takeover-switch" role="switch" aria-label="人工接管" :aria-checked="enabled"
        :disabled="stopping || (!enabled && !canStart)" data-testid="manual-takeover-toggle" @click="changeTakeover">
        人工接管 {{ enabled ? '开' : '关' }}
      </button>
      <label v-if="!enabled && !stopping" class="driver-input">
        <select v-model="mode" aria-label="人工接管输入设备" data-testid="takeover-input">
          <option value="keyboard">键盘</option>
          <option value="wheel">实体方向盘</option>
        </select>
      </label>
      <button v-if="mode === 'wheel' && !enabled && !stopping" type="button" :aria-expanded="settingsOpen"
        @click="settingsOpen = !settingsOpen">{{ calibration ? '重新标定' : '标定方向盘' }}</button>
      <button v-if="mode === 'wheel' && enabled" type="button" :disabled="!wheelPedalsIdle" @click="toggleReverse">
        {{ wheelReverse ? '倒车 R' : '前进 D' }}
      </button>
    </div>
    <p v-if="error" class="takeover-error" role="alert">{{ error }}</p>
    <p v-else-if="stopping" class="takeover-hint" role="status">正在释放控制</p>
    <p v-else-if="blockedReason" class="takeover-hint">{{ blockedReason }}</p>
    <p v-else-if="collisionAllowsTakeover && !enabled" class="takeover-hint">碰撞后可人工接管，自动运行仍锁定</p>
    <p v-else-if="enabled && mode === 'keyboard'" class="takeover-hint local-keys">
      <span>本地按键<small>松开油门滑行</small></span>
      <span v-for="hint in keyHints" :key="hint.action">
        <kbd :class="{ pressed: pressedActions.has(hint.action) }"
          :aria-label="pressedActions.has(hint.action) ? hint.keys + ' 已按下' : hint.keys">{{ hint.keys }}</kbd>
        <small>{{ hint.label }}</small>
      </span>
    </p>
    <p v-else-if="enabled" class="takeover-hint">方向盘转向 · 踏板加速和制动</p>
    <ManualTrafficReview v-if="reviewSession" :world-id="reviewSession.source.world_id"
      :ego-id="reviewSession.source.ego_id" :session-id="reviewSession.id" :active="enabled || stopping" />
    <WheelCalibrationPanel v-if="mode === 'wheel' && settingsOpen && !enabled && !stopping" @calibrated="calibrated" />
  </div>
</template>

<style scoped>
.manual-takeover { display: grid; gap: 5px; justify-items: end; font-size: 12px; text-align: right; }
.takeover-actions { display: flex; flex-wrap: wrap; justify-content: end; gap: 4px; }
.takeover-actions button,.driver-input select { min-height: 29px; padding: 3px 7px; border: 1px solid #47617a; border-radius: 4px; background: #0b1525ed; color: #f8fafc; font: inherit; }
.takeover-switch[aria-checked="true"] { background: #08764c; border-color: #6ee7b7; }
.takeover-actions button:disabled { opacity: .7; }
.takeover-hint,.takeover-error { margin: 0; padding: 3px 6px; border-radius: 4px; background: #0b1525e8; }
.local-keys { display: flex; align-items: center; gap: 4px; text-align: center; line-height: 18px; }
.local-keys small { display: block; font-size: 10px; line-height: 15px; color: #cbd5e1; }
.local-keys kbd { display: block; width: 24px; border-radius: 3px; background: #1e293b; box-shadow: inset 0 0 0 1px #47617a; font: inherit; font-size: 11px; }
.local-keys kbd.pressed { color: #0b1120; background: #7dd3fc; box-shadow: none; }
.takeover-error { color: #fecaca; }
</style>
