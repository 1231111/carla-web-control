<script setup lang="ts">
import { computed } from 'vue'
import { angleText, centerOfMassNote, type BodyVelocityAngle } from '../../simulation/models/bodyVelocity'

const props = defineProps<{
  sample: BodyVelocityAngle
  clock?: { frame: number; simulationTime: number } | null
}>()
const aligned = computed(() => {
  const { sample, clock } = props
  return !!clock && Number.isSafeInteger(clock.frame) && sample.frame === clock.frame
    && Number.isFinite(clock.simulationTime) && sample.simulationTime === clock.simulationTime
    && sample.referencePoint === 'carla-actor-origin-estimate' && sample.centerOfMassSideslipDeg === null
})
const reading = computed(() => {
  const s = props.sample
  if (!aligned.value || s.status === 'invalid') return '帧或来源未核实'
  if (s.status === 'stationary') return '静止，夹角无定义'
  if (s.status === 'low-longitudinal') return `纵向速度绝对值低于 ${s.minimumAbsLongitudinalMps} m/s，未计算`
  if (s.status === 'missing') return '缺少自车运动数据'
  if (!['forward', 'reverse'].includes(s.status) || !Number.isFinite(s.angleDeg)) return '观测无效'
  return `${s.status === 'reverse' ? '逆向' : '前进'} · ${angleText(s.angleDeg)}（向右为正）`
})
</script>

<template>
  <dt>车体原点速度夹角估计</dt>
  <dd data-testid="body-velocity-angle">
    {{ reading }}
    <template v-if="aligned && sample.status !== 'invalid' && sample.status !== 'missing' &&
      sample.longitudinalMps != null && sample.lateralMps != null &&
      Number.isFinite(sample.longitudinalMps) && Number.isFinite(sample.lateralMps)">
      · 纵向 {{ sample.longitudinalMps.toFixed(3) }} / 横向 {{ sample.lateralMps.toFixed(3) }} m/s
    </template>
    <div class="velocity-note">{{ centerOfMassNote }}</div>
  </dd>
</template>

<style scoped>
.velocity-note { color: var(--aw-color-text-secondary); }
</style>
