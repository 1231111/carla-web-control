<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { EngineConnectionStabilizer } from './support/connectionHealth.mjs'
const props = defineProps<{ status: any; sensorFeed?: any; receivedAtMs: number; channelConnected?: boolean }>()
const clock = ref(performance.now()), stabilizer = new EngineConnectionStabilizer()
const timer = setInterval(() => { clock.value = performance.now() }, 500)
onBeforeUnmount(() => clearInterval(timer))
const observation = computed(() => {
  const health = props.sensorFeed?.engineHealth ?? props.status?.connection_health
  return stabilizer.observe(health, { status: props.status, worldId: props.sensorFeed?.session?.world_id ?? props.status?.world_id,
    channelConnected: props.channelConnected ?? true, elapsedMs: Math.max(0, clock.value - (props.sensorFeed?.engineHealthReceivedAtMs ?? props.receivedAtMs)) })
})
const neutral = (value: string) => value?.replace(/carla/gi, '仿真引擎')
</script>
<template><span class="live-connection" :class="observation.className" :title="neutral(observation.detail)" data-testid="live-engine-connection">{{ neutral(observation.label) }}</span></template>
<style scoped>
.live-connection { display: inline-flex; align-items: center; border: 1px solid var(--aw-color-border); border-radius: 4px; padding: 5px 10px; font-size: 12px; color: var(--aw-color-text-secondary); white-space: nowrap; }
.live-connection.online { color: var(--aw-color-success); border-color: #20563a; background: #123b261f; }
.live-connection.offline { color: var(--aw-color-danger); border-color: #5f2f3b; }
.live-connection.pending, .live-connection.degraded { color: var(--aw-color-warning); border-color: #685027; }
</style>
