<template>
  <div class="curve-chart" data-testid="curve-chart">
    <svg :viewBox="`0 0 ${W} ${H}`" preserveAspectRatio="none" aria-label="速度、加速度与转向实时曲线">
      <line :x1="0" :y1="H / 2" :x2="W" :y2="H / 2" class="axis" />
      <polyline v-if="speedPoints" :points="speedPoints" class="line-speed" />
      <polyline v-if="accelPoints" :points="accelPoints" class="line-accel" />
      <polyline v-if="steerPoints" :points="steerPoints" class="line-steer" />
    </svg>
    <div class="legend">
      <span class="lg-speed">— 速度 {{ latestSpeed }} km/h</span>
      <span class="lg-accel">— 加速度 {{ latestAccel }} m/s²</span>
      <span class="lg-steer">— 转向 {{ latestSteer }}</span>
      <span class="note">最近 {{ points.length }} 个采样（约 {{ windowSeconds }}s，环形缓存）</span>
    </div>
    <p v-if="points.length < 2" class="empty">等待运行数据…</p>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { CurvePoint } from '../../simulation/models/types'

const props = defineProps<{
  points?: CurvePoint[]
}>()

const W = 600
const H = 120
const SPEED_MAX = 30 // m/s（归一化上限）
const STEER_MAX = 0.6 // rad（归一化上限）
const ACCEL_MAX = 10 // m/s²（归一化上限；加速度带符号，中线为 0）

const points = computed(() => props.points ?? [])

function toPoints(values: number[], max: number): string | null {
  const n = values.length
  if (n < 2) return null
  return values
    .map((v, i) => {
      const x = (i / (n - 1)) * W
      const t = Math.min(1, Math.max(0, Math.abs(v) / max))
      // 速度用绝对值归一化；转向保留符号（中线为 0）。
      const y = v >= 0 ? H - t * H : H / 2 + (Math.abs(v) / max) * (H / 2)
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
}

const speedPoints = computed(() => toPoints(points.value.map((p) => p.speed), SPEED_MAX))
// P14：加速度（带符号，中线为 0；±10 m/s² 归一化）。
const accelPoints = computed(() => {
  const values = points.value.map((p) => p.accel)
  const n = values.length
  if (n < 2) return null
  return values
    .map((v, i) => {
      const x = (i / (n - 1)) * W
      const y = H / 2 - (Math.min(1, Math.max(-1, v / ACCEL_MAX)) * H) / 2
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
})
const steerPoints = computed(() => {
  const values = points.value.map((p) => p.steer)
  const n = values.length
  if (n < 2) return null
  return values
    .map((v, i) => {
      const x = (i / (n - 1)) * W
      const y = H / 2 - (Math.min(1, Math.max(-1, v / STEER_MAX)) * H) / 2
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
})
const latestSpeed = computed(() => {
  const p = points.value[points.value.length - 1]
  return p ? (p.speed * 3.6).toFixed(0) : '—'
})
const latestAccel = computed(() => {
  const p = points.value[points.value.length - 1]
  return p ? p.accel.toFixed(2) : '—'
})
const latestSteer = computed(() => {
  const p = points.value[points.value.length - 1]
  return p ? p.steer.toFixed(2) : '—'
})
const windowSeconds = computed(() => Math.round(points.value.length / 10))
</script>

<style scoped>
.curve-chart {
  height: 100%;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.curve-chart svg {
  flex: 1;
  min-height: 0;
  width: 100%;
  background: var(--aw-color-background);
  border: 1px solid var(--aw-color-border);
  border-radius: var(--aw-radius-md);
}
.axis {
  stroke: var(--aw-color-border);
  stroke-width: 1;
}
.line-speed {
  fill: none;
  stroke: var(--aw-color-primary);
  stroke-width: 1.5;
  vector-effect: non-scaling-stroke;
}
.line-accel {
  fill: none;
  stroke: var(--aw-color-success);
  stroke-width: 1.5;
  vector-effect: non-scaling-stroke;
}
.line-steer {
  fill: none;
  stroke: var(--aw-color-warning);
  stroke-width: 1.5;
  vector-effect: non-scaling-stroke;
}
.legend {
  display: flex;
  gap: 16px;
  font-size: var(--aw-font-size-sm);
  color: var(--aw-color-text-primary);
}
.lg-speed {
  color: var(--aw-color-primary);
}
.lg-accel {
  color: var(--aw-color-success);
}
.lg-steer {
  color: var(--aw-color-warning);
}
.note {
  color: var(--aw-color-text-secondary);
  margin-left: auto;
}
.empty {
  margin: 0;
  font-size: var(--aw-font-size-sm);
  color: var(--aw-color-text-secondary);
}
</style>
