<template>
  <div class="cp">
    <div class="row">
      <span>Autoware Control</span>
      <AwButton
        size="small"
        :variant="autowareOn ? 'success' : 'default'"
        :aria-label="autowareOn ? '关闭 Autoware 控制' : '开启 Autoware 控制'"
        @click="$emit('toggle-autoware')"
        >{{ autowareOn ? 'ON' : 'OFF' }}</AwButton
      >
    </div>

    <div class="label">Control Mode</div>
    <div class="seg">
      <AwButton
        v-for="m in ['Auto', 'Local', 'Remote', 'Stop']"
        :key="m"
        size="small"
        :variant="mode === m ? 'primary' : 'default'"
        :aria-label="`控制模式 ${m}`"
        @click="$emit('set-mode', m)"
        >{{ m }}</AwButton
      >
    </div>
    <p v-if="mode === 'Local'" class="note">
      Keyboard is a demo input device: W/S throttle/brake, A/D steer. Sends PUT /engine/vehicle/control.
    </p>

    <div class="card">
      <div class="k">Routing</div>
      <div class="v">{{ routeSet ? 'Set — demo route active' : 'Unset' }}</div>
      <AwButton size="small" @click="$emit('set-route')">Set Route</AwButton>
    </div>

    <div class="card">
      <div class="k">Localization</div>
      <div class="v ok">Initialized</div>
    </div>
    <div class="card">
      <div class="k">Motion</div>
      <div class="v">{{ motion }}</div>
    </div>
    <div class="card">
      <div class="k">MRM State</div>
      <div class="v">{{ emergency ? 'MRM Active' : 'Normal' }}</div>
    </div>
    <div class="card">
      <div class="k">MRM Behavior</div>
      <div class="v">{{ emergency ? 'Minimal risk manoeuvre — stopped' : '—' }}</div>
    </div>

    <div class="label">Set Velocity Limit — {{ velocityLimit }} km/h</div>
    <AwSlider
      :model-value="velocityLimit"
      :min="0"
      :max="120"
      aria-label="限速"
      @change="onVel"
    />
    <p class="note">Updates backend via PUT /engine/vehicle/control (targetSpeed).</p>

    <AwButton
      v-if="!emergency"
      variant="danger"
      aria-label="紧急停止"
      @click="$emit('request-emergency')"
      >Set Emergency</AwButton
    >
    <AwButton v-else aria-label="清除紧急状态" @click="$emit('clear-emergency')"
      >Reset / Clear Emergency</AwButton
    >
    <p class="note">
      Emergency stops the run (POST /engine/run/stop) and shows MRM Active. Demo state only — not a
      certified safety function.
    </p>

    <div class="card">
      <div class="k">Algorithm</div>
      <div class="v">{{ algorithmName }} — {{ algorithmStatus }}</div>
    </div>
    <div class="card">
      <div class="k">Sensors</div>
      <div class="v">Camera {{ sensors.camera }} · LiDAR {{ sensors.lidar }} · Radar {{ sensors.radar }}</div>
    </div>
  </div>
</template>
<script setup lang="ts">
import { AwButton, AwSlider } from '../../../shared/components'

defineProps<{
  autowareOn: boolean
  mode: string
  routeSet: boolean
  motion: string
  emergency: boolean
  velocityLimit: number
  algorithmName: string
  algorithmStatus: string
  sensors: { camera: string; lidar: string; radar: string }
}>()
const emit = defineEmits<{
  (e: 'toggle-autoware'): void
  (e: 'set-mode', m: string): void
  (e: 'set-route'): void
  (e: 'set-velocity-limit', v: number): void
  (e: 'request-emergency'): void
  (e: 'clear-emergency'): void
}>()
function onVel(v: number) {
  emit('set-velocity-limit', v)
}
</script>
<style scoped>
.cp {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px;
  color: var(--aw-color-text-primary);
  font-size: var(--aw-font-size-md);
}
.row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-weight: 600;
}
.label {
  font-size: 11px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--aw-color-text-secondary);
}
.seg {
  display: flex;
  gap: 4px;
}
.seg > * {
  flex: 1;
}
.card {
  background: var(--aw-color-panel-secondary);
  border: 1px solid var(--aw-color-border);
  border-radius: var(--aw-radius-md);
  padding: 9px 10px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.k {
  color: var(--aw-color-text-secondary);
  font-size: 11px;
}
.v {
  font-weight: 600;
}
.v.ok {
  color: var(--aw-color-success);
}
.note {
  font-size: 11px;
  color: var(--aw-color-text-secondary);
  margin: 0;
  line-height: 1.4;
}
</style>
