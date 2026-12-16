<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { AwButton, AwSelect } from '../../../shared/components'
import type { OptionItem } from '../../../shared/components/types'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { actorsSnapshotFresh, type LiveObject } from '../../live-engine/models/merge'
import { drivingMetrics, VEHICLE_STALE_AFTER_MS } from '../../live-engine/models/presentation/drivingMetrics.mjs'
import { displayEngineText } from '../../live-engine/models/presentation/displayEngineText.mjs'
import { finiteNumber, formatNumber, normalizeTelemetry } from '../../live-engine/models/presentation/telemetry.mjs'
import { SENSOR_TITLES } from '../../live-engine/models/presentation/sensorCards'

const emit = defineEmits<{ collapse: [] }>()
const live = useLiveEngineStore()
// The parent owns the subscription. This clock only ages observations during silence.
const now = ref(performance.now())
const clock = setInterval(() => { now.value = performance.now() }, 500)
onBeforeUnmount(() => clearInterval(clock))
const session = computed(() => live.sensorFeed?.session ?? live.status?.sensor_session)
const connected = computed(() => live.connected && session.value?.active !== false)
const world = computed(() => session.value?.world_id ?? live.status?.world_id)
const egoId = computed(() => session.value && 'ego_id' in session.value ? session.value.ego_id : live.status?.ego?.id)
const vehicle = computed(() => live.vehicleStatus ?? live.status)
const ego = computed(() => {
  const source = vehicle.value
  if (!connected.value || !Number.isSafeInteger(egoId.value) || source?.ego?.id !== egoId.value) return null
  if (world.value != null && source?.world_id != null && String(source.world_id) !== String(world.value)) return null
  return source?.ego as LiveObject
})
const metrics = computed(() => drivingMetrics(vehicle.value, {
  now: now.value, connected: !!ego.value, worldId: world.value, parentId: egoId.value,
  statusReceivedAtMs: live.vehicleReceivedAtMs ?? live.statusReceivedAtMs,
}))
const statusFresh = computed(() => {
  const freshness = live.status?.status_freshness, age = finiteNumber(freshness?.age_ms)
  return connected.value && freshness?.state === 'live' && age !== null && age >= 0
    && age + Math.max(0, now.value - live.statusReceivedAtMs) < VEHICLE_STALE_AFTER_MS
})
const actorLane = computed(() => {
  const feed = live.actorsFeed
  return actorsSnapshotFresh(feed, live.actorsReceivedAtMs, now.value)
    && (feed?.world_id == null || String(feed.world_id) === String(world.value))
    && (feed?.ego_id == null || String(feed.ego_id) === String(egoId.value))
})
const objects = computed(() => {
  const result = new Map<number, LiveObject>()
  if (ego.value) result.set(ego.value.id, ego.value)
  // The store's computed actors list cannot expire on its own when the feed goes quiet.
  const actors = actorLane.value ? live.actors : statusFresh.value ? live.status?.actors : null
  if (connected.value && Array.isArray(actors)) {
    for (const actor of actors) {
      if (Number.isSafeInteger(actor?.id) && actor.id >= 0 && actor.id !== egoId.value) result.set(actor.id, actor)
    }
  }
  return result
})
const selection = ref<number | null>(null)
watch([() => live.sourceGeneration, () => live.sourceKey, world, egoId], () => { selection.value = null })
watch(objects, current => {
  if (selection.value !== null && !current.has(selection.value)) selection.value = null
})
const selected = computed<LiveObject | undefined>(() => objects.value.get(selection.value ?? egoId.value) ?? objects.value.values().next().value)
const isEgo = computed(() => !!ego.value && selected.value === ego.value)
const fresh = computed(() => isEgo.value ? metrics.value.worldFresh : actorLane.value || statusFresh.value)
const roles: Record<string, string> = { walker: '行人', vehicle: '车辆', traffic: '交通设施' }
const options = computed<OptionItem[]>(previous => {
  const next = Array.from(objects.value, ([id, actor]) => {
    const type = typeof actor.type === 'string' ? actor.type.split('.')[0] : ''
    const role = id === egoId.value ? '自车' : roles[type] ?? '对象'
    return { value: id, label: `${role}  #${id}` }
  })
  // Keep the dropdown stable as the same objects move at 10 Hz.
  return previous?.length === next.length && next.every((item, i) => previous[i].label === item.label) ? previous : next
})
const empty = computed(() => {
  if (!live.status) return live.lastError ? '引擎状态不可用' : '等待引擎状态'
  if (!connected.value) return live.status.connected === false ? '引擎未连接' : '等待会话就绪'
  return statusFresh.value ? '当前场景暂无可观察对象' : '等待场景数据更新'
})
const controls = computed(() => [
  { label: '油门', value: metrics.value.throttleInput },
  { label: '制动', value: metrics.value.brakeInput },
  { label: '转向输入', value: metrics.value.steeringInput, signed: true },
])
const sensors = computed(() => {
  const readings = normalizeTelemetry(live.telemetry, { connected: !!ego.value, now: now.value, snapshotReceivedAtMs: live.telemetryReceivedAtMs })
  return SENSOR_TITLES.map(([key, , label]) => {
    const sensor = readings[key]
    const matched = ego.value && sensor.parentId === ego.value.id
    return { key, label, state: !matched && sensor.source ? 'waiting' : sensor.status,
      text: !matched && sensor.source ? '来源待核验' : sensor.label, id: matched ? sensor.sensorId : null }
  })
})
const safety = computed(() => statusFresh.value && ego.value && live.status?.ego?.id === ego.value.id ? live.status?.safety : null)
const speed = computed(() => isEgo.value ? metrics.value.speedKmh : finiteNumber(selected.value?.speed_kmh))
</script>

<template>
  <aside class="bench-inspector" aria-label="检查器" data-testid="bench-inspector">
    <header>
      <strong>检查器</strong><span>只读观察</span>
      <AwButton size="small" aria-label="折叠检查器" data-testid="bench-inspector-collapse" @click="emit('collapse')">折叠 ›</AwButton>
    </header>
    <section>
      <h3>SELECTED OBJECT / 选中对象</h3>
      <template v-if="selected">
        <AwSelect :model-value="selected.id" :options="options" :clearable="false" aria-label="选择观察对象"
          @update:model-value="value => selection = typeof value === 'number' ? value : null" />
        <div class="identity">
          <strong>{{ displayEngineText(selected.type || '类型未知') }}</strong>
          <span :class="fresh ? 'live' : 'delayed'">{{ fresh ? '引擎回读' : '数据延迟' }}</span>
        </div>
        <dl>
          <dt>速度 km/h</dt><dd>{{ fresh && speed != null && speed >= 0 ? formatNumber(speed) : '—' }}</dd>
          <dt>位置 X / Y / Z (m)</dt>
          <dd>{{ fresh ? ['x', 'y', 'z'].map(axis => formatNumber(selected?.location?.[axis], 2)).join(' / ') : '—' }}</dd>
          <dt>朝向 °</dt><dd>{{ fresh ? formatNumber(selected.rotation?.yaw) : '—' }}</dd>
          <template v-if="selected.traffic_light_state">
            <dt>信号灯状态</dt><dd>{{ fresh ? selected.traffic_light_state : '—' }}</dd>
          </template>
        </dl>
        <template v-if="isEgo">
          <div v-for="item in controls" :key="item.label" class="control">
            <div>{{ item.label }}<b>{{ item.value === null ? '—' : formatNumber(item.value * 100, 0) + '%' }}</b></div>
            <div class="track" :class="{ signed: item.signed }" aria-hidden="true">
              <i v-if="item.value !== null" :style="{
                left: item.signed ? 50 + Math.min(0, item.value) * 50 + '%' : '0',
                width: Math.abs(item.value) * (item.signed ? 50 : 100) + '%',
              }" />
            </div>
          </div>
        </template>
      </template>
      <div v-else class="empty" role="status">
        <svg viewBox="0 0 32 32" width="32" height="32" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
          <path d="M3 11V4h7m12 0h7v7m0 10v7h-7m-12 0H3v-7M8 22v-6l3-6h10l3 6v6m-16-2h16M9 15h14m-12 2.5h2m6 0h2" />
        </svg>
        {{ empty }}
        <small v-if="live.lastError">{{ displayEngineText(live.lastError) }}</small>
      </div>
    </section>
    <section>
      <h3>SENSORS / 自车传感器</h3>
      <dl v-if="ego">
        <template v-for="sensor in sensors" :key="sensor.key">
          <dt>{{ sensor.label }} <small v-if="sensor.id != null">#{{ sensor.id }}</small></dt>
          <dd :class="sensor.state">{{ sensor.text }}</dd>
        </template>
      </dl>
      <p v-else>尚无自车传感器数据</p>
    </section>
    <section>
      <h3>SAFETY / 自车安全状态</h3>
      <dl>
        <dt>安全停车锁</dt>
        <dd :class="{ fault: safety?.emergency_stop === true }">{{ safety?.emergency_stop === true ? '已触发' : safety?.emergency_stop === false ? '未触发' : '待核验' }}</dd>
        <dt>引擎自动驾驶</dt>
        <dd>{{ !statusFresh || !ego || typeof live.status?.autopilot_enabled !== 'boolean' ? '待核验' : live.status.autopilot_enabled ? '已开启' : '未开启' }}</dd>
      </dl>
      <p v-if="safety?.emergency_stop && safety.reason" class="fault">{{ displayEngineText(safety.reason) }}</p>
    </section>
    <nav aria-label="检查器相关功能">
      <RouterLink to="/vehicles">车辆资源</RouterLink>
      <RouterLink to="/sensors">传感器资源</RouterLink>
      <RouterLink to="/sim-workstation" target="_blank" rel="noopener">仿真工作站 ↗</RouterLink>
    </nav>
  </aside>
</template>

<style scoped>
.bench-inspector {
  --muted: var(--bench-muted, var(--aw-color-text-secondary));
  min-height: 0; min-width: 0; overflow-y: auto; overscroll-behavior: contain;
  border-left: 1px solid var(--bench-line); background: #14181a;
  color: var(--aw-color-text-primary); font-size: 12px; line-height: 1.5; padding: 0 13px;
  overflow-wrap: anywhere; font-variant-numeric: tabular-nums;
}
header, .identity, nav, .control > div { display: flex; gap: 8px; align-items: center; justify-content: space-between; }
header { position: sticky; top: 0; z-index: 2; min-height: 44px; background: inherit; border-bottom: 1px solid var(--bench-line); }
header strong { letter-spacing: .08em; font-size: 12.5px; }
header span { margin-right: auto; color: var(--muted); }
header .aw-button { font-size: 11px; }
section { padding: 12px 0 14px; border-bottom: 1px solid var(--bench-line); }
h3 { color: var(--muted); font: 700 10.5px/16px var(--bench-mono); letter-spacing: .14em; margin: 0 0 10px; }
.aw-select { width: 100%; }
.aw-select :deep(.el-select__wrapper) { min-height: 34px; background: var(--bench-inset); }
.identity { margin: 11px 0; font-size: 14px; font-weight: 600; }
.identity span { flex: none; font-size: 11px; padding: 2px 8px; border-radius: 3px; border: 1px solid currentColor; }
dl { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 8px; align-items: baseline; margin: 0; }
dt { color: var(--muted); }
dd { text-align: right; margin: 0; font-weight: 600; font-family: var(--bench-mono); font-size: 11.5px; }
p, small, .empty { color: var(--muted); }
p { margin: 8px 0 0; }
.empty { display: grid; justify-items: center; gap: 10px; padding: 22px 0; text-align: center; }
.control { margin-top: 14px; }
.track { height: 5px; margin-top: 8px; border-radius: 2px; position: relative; background: #262d30; overflow: hidden; }
.track i { position: absolute; border-radius: inherit; height: 100%; background: var(--aw-color-primary);
  transition: width .18s ease-out, left .18s ease-out; }
.signed::after { content: ''; height: 10px; width: 1px; background: var(--muted); position: absolute; left: 50%; }
.live, a:last-child { color: var(--aw-color-primary); }
.delayed, .stale { color: var(--aw-color-warning); }
.fault { color: var(--aw-color-danger); }
nav { padding: 14px 0; flex-wrap: wrap; }
a { color: inherit; text-decoration: none; }
a:hover { text-decoration: underline; }
</style>
