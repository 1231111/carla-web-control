<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { actorsSnapshotFresh, type LiveObject } from '../../live-engine/models/merge'
import type { ExecutionMode } from '../../requirements/models/capabilityRegistry'

const props = defineProps<{ mode: ExecutionMode }>()
const live = useLiveEngineStore()
const now = ref(performance.now())
const clock = setInterval(() => { now.value = performance.now() }, 500)
onBeforeUnmount(() => clearInterval(clock))

const session = computed(() => live.sensorFeed?.session ?? live.status?.sensor_session)
const egoId = computed(() => session.value && 'ego_id' in session.value ? session.value.ego_id : live.status?.ego?.id)
const participants = computed<LiveObject[]>(() => {
  if (!live.connected) return []
  const result = new Map<number, LiveObject>()
  const ego = live.status?.ego
  if (ego && Number.isSafeInteger(ego.id)) result.set(ego.id, ego)
  const fresh = actorsSnapshotFresh(live.actorsFeed, live.actorsReceivedAtMs, now.value)
  const actors = fresh ? live.actors : live.status?.actors
  if (Array.isArray(actors)) {
    for (const actor of actors) {
      if (Number.isSafeInteger(actor?.id) && actor.id >= 0) result.set(actor.id, actor)
    }
  }
  return [...result.values()]
})
const roleOf = (actor: LiveObject) => {
  if (actor.id === egoId.value) return props.mode === 'multi-vut' ? 'VUT 主车' : '被测主车'
  const type = typeof actor.type === 'string' ? actor.type.split('.')[0] : ''
  return type === 'walker' ? '行人' : type === 'vehicle' ? '交通车辆' : '参与者'
}
const controllerOf = (actor: LiveObject) => {
  if (actor.id === egoId.value) {
    return props.mode === 'multi-vut' ? '云控调度 · BSM 上行'
      : props.mode === 'hil' ? 'HIL 硬件控制器' : 'AI 算法接入'
  }
  return props.mode === 'multi-vut' && String(actor.type ?? '').startsWith('vehicle')
    ? '云控调度 · BSM 上行' : '行为引擎 / TrafficManager'
}
const steps = ['状态', '决策', '安全校验', '控制', '证据']
</script>

<template>
  <section class="chain-panel" aria-label="参与者并行责任链" data-testid="participant-chain">
    <header>
      <strong>参与者并行责任链</strong>
      <span>按当前场景动态填充 · 并行计算 → 汇总动作 → 唯一世界时钟 tick</span>
      <b>{{ participants.length }} 个参与者</b>
    </header>
    <div v-if="participants.length" class="chains">
      <article v-for="actor in participants" :key="actor.id" class="chain">
        <div class="who">
          <strong>{{ roleOf(actor) }} #{{ actor.id }}</strong>
          <small>{{ actor.type || '类型待核验' }} · {{ controllerOf(actor) }}</small>
        </div>
        <ol>
          <li v-for="step in steps" :key="step">{{ step }}</li>
        </ol>
      </article>
    </div>
    <p v-else class="empty" role="status">
      {{ live.connected ? '当前场景暂无参与者回读，等待场景数据更新。' : '引擎未连接，参与者责任链未接入。连接真实会话后按场景动态填充。' }}
    </p>
    <footer class="friction" aria-label="路面与轮胎摩擦">
      <span><b>路面摩擦区域 μ</b> 未接入逐轮回读</span>
      <span><b>轮胎因子</b> 车辆档案配置 · 来源待标注</span>
      <span><b>有效摩擦</b> 未接入（地面 μ × 轮胎因子）</span>
      <small>配置值见工作站动力学弹层 / 道路与环境；无后端逐轮数据时不显示推算值。</small>
    </footer>
  </section>
</template>

<style scoped>
.chain-panel { border: 1px solid var(--bench-line); background: #14181a; border-radius: 4px; padding: 9px 12px; }
header { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; }
header strong { font-size: 12.5px; letter-spacing: .06em; }
header span, .empty, footer small { color: var(--bench-muted); font-size: 11.5px; }
header b { margin-left: auto; font: 600 11.5px var(--bench-mono); color: var(--aw-color-primary); }
.chains { display: grid; gap: 5px; margin-top: 9px; max-height: 216px; overflow: auto; }
.chain { display: grid; grid-template-columns: minmax(180px, 260px) 1fr; gap: 12px; align-items: center;
  padding: 6px 10px; border: 1px solid var(--bench-line); border-radius: 4px; background: #171c1e; }
.who strong { display: block; font-size: 12.5px; }
.who small { color: var(--bench-muted); font-size: 11px; overflow-wrap: anywhere; }
ol { display: flex; gap: 0; margin: 0; padding: 0; list-style: none; }
li { flex: 1; text-align: center; font-size: 11.5px; padding: 5px 2px; color: var(--aw-color-text-secondary);
  border: 1px solid var(--bench-line); background: #121617; position: relative; overflow: hidden; }
li::after { content: ''; position: absolute; inset: auto 0 0; height: 2px;
  background: repeating-linear-gradient(90deg, rgb(53 208 127 / 55%) 0 10px, transparent 10px 28px);
  animation: bench-flow 1.8s linear infinite; }
li + li { border-left: 0; }
.empty { margin: 10px 0 0; }
.friction { display: flex; gap: 8px 22px; flex-wrap: wrap; margin-top: 9px; padding-top: 8px;
  border-top: 1px solid var(--bench-line); font-size: 11.5px; color: var(--aw-color-text-secondary);
  font-variant-numeric: tabular-nums; }
.friction b { color: var(--aw-color-text-primary); font-weight: 600; font-family: var(--bench-mono); font-size: 11.5px; }
@media (max-width: 760px) { .chain { grid-template-columns: 1fr; } }
</style>
