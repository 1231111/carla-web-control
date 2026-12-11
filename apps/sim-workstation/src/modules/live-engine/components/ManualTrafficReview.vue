<script setup lang="ts">
import { computed, shallowRef, watch } from 'vue'
import type { LiveObject } from '../models/merge'
import { liveRequest } from '../services/liveEngine'

interface TrafficEvent {
  id: string
  kind: 'red-stop-line' | 'wrong-turn'
  status: 'confirmed' | 'review-required'
  worldId: string
  egoId: number
  frame: number
  simulationTime: number
}

interface TrafficReview {
  active: boolean
  coverage: 'observing' | 'unavailable' | 'inactive'
  events: TrafficEvent[]
  counts: { confirmed: number; reviewRequired: number }
  coveredTransitions?: number
  turnRuleJunctionId?: number | null
}

const props = defineProps<{ worldId: string; egoId: number; sessionId: string; active: boolean }>()
const result = shallowRef<TrafficReview | null>(null)
const unavailable = shallowRef(false)
const isCount = (value: unknown): value is number => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0

function checkedReview(value: LiveObject, worldId: string, egoId: number, sessionId: string): TrafficReview {
  if (value.scope !== 'manual-driving' || value.worldId !== worldId || value.egoId !== egoId || value.sessionId !== sessionId
      || typeof value.active !== 'boolean' || !['observing', 'unavailable', 'inactive'].includes(value.coverage)
      || !isCount(value.counts?.confirmed) || !isCount(value.counts?.reviewRequired)
      || (value.coveredTransitions !== undefined && !isCount(value.coveredTransitions))
      || (value.turnRuleJunctionId != null && !isCount(value.turnRuleJunctionId))
      || !Array.isArray(value.events) || value.events.some(event =>
        !event || typeof event.id !== 'string' || !event.id || event.worldId !== worldId || event.egoId !== egoId
        || !['red-stop-line', 'wrong-turn'].includes(event.kind) || !['confirmed', 'review-required'].includes(event.status)
        || !isCount(event.frame) || typeof event.simulationTime !== 'number'
        || !Number.isFinite(event.simulationTime) || event.simulationTime < 0)) {
    throw new Error('无法核对人工接管的交通规则记录')
  }
  return { active: value.active, coverage: value.coverage, counts: value.counts,
    coveredTransitions: value.coveredTransitions, turnRuleJunctionId: value.turnRuleJunctionId, events: value.events }
}

watch(() => [props.worldId, props.egoId, props.sessionId, props.active] as const,
  ([worldId, egoId, sessionId, active], previous, onCleanup) => {
    if (!previous || worldId !== previous[0] || egoId !== previous[1] || sessionId !== previous[2]) {
      result.value = null
      unavailable.value = false
    }
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    onCleanup(() => { controller.abort(); clearTimeout(timer) })

    async function read() {
      try {
        const value = await liveRequest('/manual-driving/traffic-review', { signal: controller.signal, cache: 'no-store' }, 2500)
        if (controller.signal.aborted) return
        result.value = checkedReview(value, worldId, egoId, sessionId)
        unavailable.value = false
      } catch {
        if (controller.signal.aborted) return
        result.value = null
        unavailable.value = true
      } finally {
        if (!controller.signal.aborted && active) timer = setTimeout(read, 1000)
      }
    }
    void read()
  }, { immediate: true })

const latestEvents = computed(() => {
  const byKind = new Map<TrafficEvent['kind'], TrafficEvent>()
  for (const event of result.value?.events ?? []) {
    const last = byKind.get(event.kind)
    if (!last || event.frame >= last.frame) byKind.set(event.kind, event)
  }
  return [...byKind.values()].sort((a, b) => b.frame - a.frame)
})
const summary = computed(() => {
  if (unavailable.value || result.value?.coverage === 'unavailable') return '交通规则观测暂不可用'
  if (!result.value) return '正在读取交通规则评估'
  if (!result.value.counts.confirmed && !result.value.counts.reviewRequired) return '暂无已记录事件'
  return `确认 ${result.value.counts.confirmed} · 待核对 ${result.value.counts.reviewRequired}`
})
function eventLabel(event: TrafficEvent) {
  if (event.kind === 'red-stop-line') return event.status === 'confirmed' ? '闯红灯' : '红灯时越过停止线 · 待核对'
  return event.status === 'confirmed' ? '未按车道规定转向' : '车道转向 · 待核对'
}
</script>

<template>
  <div class="traffic-review" data-testid="manual-traffic-review">
    <p role="status">
      <strong>交通规则评估</strong><span>{{ summary }}</span>
      <small v-if="result?.coveredTransitions !== undefined">已核对转向 {{ result.coveredTransitions }} 次</small>
      <small v-if="typeof result?.turnRuleJunctionId === 'number'">转向规则 · 路口 #{{ result.turnRuleJunctionId }}</small>
      <small v-else-if="result?.turnRuleJunctionId === null">当前地图暂无已核验转向规则</small>
    </p>
    <p v-for="event in latestEvents" :key="`${event.id}:${event.status}`" class="traffic-event" :class="event.status" role="alert">
      {{ eventLabel(event) }}<small>帧 {{ event.frame }}</small>
    </p>
  </div>
</template>

<style scoped>
.traffic-review { display: grid; gap: 3px; max-width: 240px; }
.traffic-review p { display: flex; flex-wrap: wrap; justify-content: end; gap: 3px 8px; margin: 0; padding: 4px 6px; border-radius: 4px; background: #0b1525ed; color: #d5e0ee; font-size: 11px; }
.traffic-review small { color: inherit; opacity: .83; }
.traffic-review .traffic-event { border-inline-end: 3px solid #f59e0b; color: #ffdf96; }
.traffic-review .traffic-event.confirmed { border-inline-end-color: #ef4444; color: #fecaca; }
</style>
