<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { AwButton } from '../../../shared/components'
import { listWheelDevices, readWheelDevice, readWheelInput, validateWheelCalibration,
  type WheelCalibration, type WheelDevice } from '../services/steeringWheel'

const emit = defineEmits<{
  calibrated: [value: { device: WheelDevice; calibration: WheelCalibration }]
}>()

const devices = shallowRef<WheelDevice[]>([])
const selectedIndex = ref<number | null>(null)
const axes = shallowRef<readonly number[]>([])
const travelDegrees = ref<number | ''>('')
const steeringAxis = ref<number | null>(null), throttleAxis = ref<number | null>(null), brakeAxis = ref<number | null>(null)
const left = ref<number | null>(null), center = ref<number | null>(null), right = ref<number | null>(null)
const throttleReleased = ref<number | null>(null), throttlePressed = ref<number | null>(null)
const brakeReleased = ref<number | null>(null), brakePressed = ref<number | null>(null)
const error = ref(''), saved = ref(false)
const device = computed(() => devices.value.find(candidate => candidate.index === selectedIndex.value))
const allCaptured = computed(() => [left, center, right, throttleReleased, throttlePressed, brakeReleased, brakePressed]
  .every(point => point.value !== null))
const allBound = computed(() => [steeringAxis, throttleAxis, brakeAxis].every(axis => axis.value !== null))
let poll: ReturnType<typeof setInterval> | undefined

function resetDraft() {
  steeringAxis.value = throttleAxis.value = brakeAxis.value = null
  left.value = center.value = right.value = null
  throttleReleased.value = throttlePressed.value = brakeReleased.value = brakePressed.value = null
  travelDegrees.value = ''; saved.value = false; axes.value = []
}

function refreshDevices() {
  const previous = device.value
  const detected = listWheelDevices()
  if (detected.length !== devices.value.length
    || detected.some((pad, index) => pad.index !== devices.value[index].index || pad.id !== devices.value[index].id))
    devices.value = detected.map(({ index, id }) => ({ index, id }))
  const selected = previous && detected.find(item => item.index === previous.index && item.id === previous.id)
  if (selected) axes.value = [...selected.axes]
  else if (previous) {
    selectedIndex.value = null
    error.value = '方向盘已断开，请重新选择并校准。'
  }
}

function disconnected(event: GamepadEvent) {
  if (device.value?.index === event.gamepad.index) {
    selectedIndex.value = null
    error.value = '方向盘已断开，请重新选择并校准。'
  }
  refreshDevices()
}

function capture(axis: number | null, write: (value: number) => void) {
  const pad = device.value && readWheelDevice(device.value)
  const value = pad && axis !== null ? pad.axes[axis] : undefined
  if (value === undefined || !Number.isFinite(value) || Math.abs(value) > 1) {
    error.value = '未读取到有效轴数据，请确认设备和轴。'
    return
  }
  error.value = ''
  write(value)
  saved.value = false
}

function apply() {
  const selected = device.value, pad = selected && readWheelDevice(selected)
  if (!selected || !pad || !allCaptured.value || !allBound.value || typeof travelDegrees.value !== 'number') {
    error.value = '请选择设备、绑定并采集各轴，然后填写当前设备的总转角。'
    return
  }
  const calibration: WheelCalibration = {
    travelDegrees: travelDegrees.value,
    steering: { axis: steeringAxis.value!, left: left.value!, center: center.value!, right: right.value! },
    throttle: { axis: throttleAxis.value!, released: throttleReleased.value!, pressed: throttlePressed.value! },
    brake: { axis: brakeAxis.value!, released: brakeReleased.value!, pressed: brakePressed.value! },
  }
  error.value = validateWheelCalibration(calibration, pad.axes.length) ?? ''
  if (error.value) return
  const input = readWheelInput(pad, calibration)
  if (!input) { error.value = '方向盘当前读数无效，请重新检查设备。'; return }
  emit('calibrated', { device: selected, calibration })
  saved.value = true
}

watch(selectedIndex, index => {
  resetDraft()
  if (index !== null) {
    error.value = ''
    refreshDevices()
  }
}, { flush: 'sync' })
watch(steeringAxis, () => { left.value = center.value = right.value = null; saved.value = false })
watch(throttleAxis, () => { throttleReleased.value = throttlePressed.value = null; saved.value = false })
watch(brakeAxis, () => { brakeReleased.value = brakePressed.value = null; saved.value = false })
watch(travelDegrees, () => { saved.value = false })
onMounted(() => {
  refreshDevices()
  poll = setInterval(refreshDevices, 200)
  window.addEventListener('gamepadconnected', refreshDevices)
  window.addEventListener('gamepaddisconnected', disconnected)
})
onBeforeUnmount(() => {
  clearInterval(poll)
  window.removeEventListener('gamepadconnected', refreshDevices)
  window.removeEventListener('gamepaddisconnected', disconnected)
})

const signed = (value: number | null) => value == null || !Number.isFinite(value) ? '—' : value.toFixed(2)
</script>

<template>
  <form class="wheel-calibration" aria-label="方向盘校准" @submit.prevent="apply">
    <div class="row">
      <label for="wheel-device">实体方向盘</label>
      <select id="wheel-device" v-model="selectedIndex">
        <option :value="null" disabled>选择设备</option>
        <option v-for="pad in devices" :key="`${pad.index}:${pad.id}`" :value="pad.index">{{ pad.id }}（{{ pad.index + 1 }}）</option>
      </select>
      <AwButton size="small" @click="refreshDevices">刷新</AwButton>
    </div>
    <p v-if="!devices.length" class="hint">连接设备后，在此页转动方向盘或按设备按键，再刷新设备列表。</p>
    <template v-if="device">
      <p class="hint">转动方向盘或踩踏板，选择读数随之变化的轴。方向盘独立选轴，油门和制动可按设备设置共用一轴。</p>
      <div class="row">
        <label for="wheel-travel">总转角（°）</label>
        <input id="wheel-travel" v-model.number="travelDegrees" type="number" step="any" min="1" placeholder="填写设备实际左右限位总角度">
      </div>
      <div class="row">
        <label for="wheel-steering">转向轴</label>
        <select id="wheel-steering" v-model="steeringAxis">
          <option :value="null" disabled>选择轴</option>
          <option v-for="(value, index) in axes" :key="index" :value="index">轴 {{ index + 1 }} · {{ signed(value) }}</option>
        </select>
      </div>
      <div class="capture-row">
        <AwButton size="small" :disabled="steeringAxis === null" @click="capture(steeringAxis, value => left = value)">采左止点 {{ signed(left) }}</AwButton>
        <AwButton size="small" :disabled="steeringAxis === null" @click="capture(steeringAxis, value => center = value)">采中位 {{ signed(center) }}</AwButton>
        <AwButton size="small" :disabled="steeringAxis === null" @click="capture(steeringAxis, value => right = value)">采右止点 {{ signed(right) }}</AwButton>
      </div>
      <div class="row">
        <label for="wheel-throttle">油门轴</label>
        <select id="wheel-throttle" v-model="throttleAxis">
          <option :value="null" disabled>选择轴</option>
          <option v-for="(value, index) in axes" :key="index" :value="index">轴 {{ index + 1 }} · {{ signed(value) }}</option>
        </select>
        <AwButton size="small" :disabled="throttleAxis === null" @click="capture(throttleAxis, value => throttleReleased = value)">采松开 {{ signed(throttleReleased) }}</AwButton>
        <AwButton size="small" :disabled="throttleAxis === null" @click="capture(throttleAxis, value => throttlePressed = value)">采踩尽 {{ signed(throttlePressed) }}</AwButton>
      </div>
      <div class="row">
        <label for="wheel-brake">制动轴</label>
        <select id="wheel-brake" v-model="brakeAxis">
          <option :value="null" disabled>选择轴</option>
          <option v-for="(value, index) in axes" :key="index" :value="index">轴 {{ index + 1 }} · {{ signed(value) }}</option>
        </select>
        <AwButton size="small" :disabled="brakeAxis === null" @click="capture(brakeAxis, value => brakeReleased = value)">采松开 {{ signed(brakeReleased) }}</AwButton>
        <AwButton size="small" :disabled="brakeAxis === null" @click="capture(brakeAxis, value => brakePressed = value)">采踩尽 {{ signed(brakePressed) }}</AwButton>
      </div>
      <AwButton variant="primary" size="small" :disabled="!allCaptured || !allBound || !travelDegrees" @click="apply">应用校准</AwButton>
    </template>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-else-if="saved" class="hint" role="status">本次校准已应用，可以开启方向盘驾驶。</p>
  </form>
</template>

<style scoped>
.wheel-calibration { display: grid; gap: 8px; max-block-size: min(50vh, 330px); overflow: auto; padding: 2px; font-size: 12px; }
.row, .capture-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.row label { min-inline-size: 76px; }
.row select, .row input { min-inline-size: 0; max-inline-size: 235px; flex: 1; border: 1px solid #475569; border-radius: 4px; padding: 3px 5px; color: #f8fafc; background: #111827; }
.capture-row { padding-inline-start: 82px; }
.hint, .error { margin: 0; line-height: 1.45; }
.hint { color: #cbd5e1; }
.error { color: #fca5a5; }
</style>
