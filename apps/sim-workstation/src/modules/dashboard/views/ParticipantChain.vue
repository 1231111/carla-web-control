<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { actorsSnapshotFresh, type LiveObject } from '../../live-engine/models/merge'
import type { ExecutionMode } from '../../requirements/models/capabilityRegistry'

const props = defineProps<{ mode: ExecutionMode }>()
const live = useLiveEngineStore()
const expanded = ref(false)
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
    ? '云控调度 · 报文上行' : '交通行为引擎'
}
const steps = ['状态', '决策', '安全校验', '控制', '证据']
/** 蓝图标识只作悬停详情，主显示中文名。 */
const nameOf = (actor: LiveObject) => {
  const type = String(actor.type ?? '')
  if (type === 'vehicle.tesla.model3') return '纯电轿车'
  if (type === 'vehicle.nissan.patrol') return '越野型多用途车'
  if (type.startsWith('vehicle.')) return '交通车辆'
  if (type.startsWith('walker.')) return '行人'
  if (type.includes('traffic_light')) return '交通信号灯'
  if (type.startsWith('traffic.')) return '交通设施'
  if (type.startsWith('sensor.')) return '传感器'
  if (type.startsWith('static.')) return '静态物体'
  return type ? '场景参与者' : '类型待核验'
}
const summary = computed(() => {
  const counts = new Map<string, number>()
  for (const actor of participants.value) counts.set(roleOf(actor), (counts.get(roleOf(actor)) ?? 0) + 1)
  return [...counts].map(([role, n]) => `${role} ${n}`).join(' · ')
})
</script>

<template>
  <section class="chain-panel" aria-label="参与者并行责任链" data-testid="participant-chain">
    <button type="button" class="summary" data-testid="chain-summary" :aria-expanded="expanded"
      title="并行计算 → 汇总动作 → 唯一世界时钟推进；点击展开逐参与者责任链"
      @click="expanded = !expanded">
      <strong>参与者责任链</strong>
      <span v-if="participants.length">{{ summary }}</span>
      <span v-else>{{ live.connected ? '暂无参与者回读' : '引擎未连接，未接入' }}</span>
      <b>{{ participants.length }} 个参与者 · 责任链抽屉 ▸</b>
    </button>
    <Teleport to="body">
    <div v-if="expanded" class="chain-overlay" data-testid="chain-drawer" @click.self="expanded = false">
    <aside class="chain-drawer" role="dialog" aria-modal="true" aria-label="参与者并行责任链">
      <header class="drawer-head"><strong>参与者责任链</strong><span>{{ participants.length }} 个参与者</span>
        <button type="button" class="drawer-close" aria-label="关闭责任链" @click="expanded = false">×</button></header>
    <div v-if="participants.length" class="chains">
      <article v-for="actor in participants" :key="actor.id" class="chain">
        <div class="who">
          <strong>{{ roleOf(actor) }} #{{ actor.id }}</strong>
          <small :title="actor.type || undefined">{{ nameOf(actor) }} · {{ controllerOf(actor) }}</small>
        </div>
        <ol>
          <li v-for="step in steps" :key="step">{{ step }}</li>
        </ol>
      </article>
    </div>
    <p v-else class="empty" role="status">
      {{ live.connected ? '当前场景暂无参与者回读，等待场景数据更新。' : '引擎未连接，参与者责任链未接入。连接真实会话后按场景动态填充。' }}
    </p>
    <footer class="friction" aria-label="路面与轮胎摩擦"
      title="配置值见工作站动力学弹层 / 道路与环境；无后端逐轮数据时不显示推算值">
      <span><b>路面摩擦 μ</b> 未接入逐轮回读</span>
      <span><b>轮胎因子</b> 车辆档案配置</span>
      <span><b>有效摩擦</b> 未接入（地面 μ × 轮胎因子）</span>
    </footer>
    </aside>
    </div>
    </Teleport>
  </section>
</template>

<style scoped>
/* 责任链：纯文字行，无面板块 */
.chain-panel { padding: 0; }
.summary { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; width: 100%;
  padding: 4px 2px; border: 0; background: transparent; cursor: pointer; text-align: left; color: inherit; }
.summary strong { font-size: 12.5px; letter-spacing: .08em; }
.summary span, .empty, footer small { color: var(--bench-muted); font-size: 11.5px; }
.summary b { margin-left: auto; font: 600 11.5px var(--bench-mono); color: var(--aw-color-primary); white-space: nowrap; }
.summary:hover strong { color: var(--aw-color-primary); }
.chain-overlay { position: fixed; inset: 0; z-index: 60; background: rgb(20 32 24 / 42%);
  backdrop-filter: blur(8px) saturate(1.3); }
.chain-drawer { position: absolute; top: 0; right: 0; height: 100%; width: min(560px, 94vw); overflow: auto;
  padding: 20px 24px; color: var(--aw-color-text-primary); background: var(--glass-bg-strong);
  backdrop-filter: var(--glass-blur); box-shadow: var(--glass-highlight), var(--glass-shadow); }
.drawer-head { display: flex; align-items: baseline; gap: 12px; margin-bottom: 12px; }
.drawer-head strong { font-size: 15px; letter-spacing: .04em; }
.drawer-head span { font-size: 12px; color: var(--bench-muted); }
.drawer-close { margin-left: auto; border: 0; background: transparent; cursor: pointer; font-size: 20px;
  color: var(--aw-color-text-secondary); padding: 2px 6px; }
.drawer-close:hover { color: var(--aw-color-primary); }
.chains { display: grid; gap: 7px; margin-top: 8px;  }
.chain { display: grid; grid-template-columns: minmax(200px, 300px) 1fr; gap: 16px; align-items: baseline; }
.who strong { font-size: 12.5px; margin-right: 10px; }
.who small { color: var(--bench-muted); font-size: 11px; overflow-wrap: anywhere; }
ol { display: flex; gap: 6px; margin: 0; padding: 0; list-style: none; flex-wrap: wrap; }
li { font-size: 11.5px; color: var(--aw-color-text-secondary); }
li + li::before { content: '→'; margin-right: 6px; color: var(--aw-color-primary); opacity: .75; }
.empty { margin: 6px 0 0; }
.friction { display: flex; gap: 8px 26px; flex-wrap: wrap; margin-top: 9px; font-size: 11.5px;
  color: var(--aw-color-text-secondary); font-variant-numeric: tabular-nums; }
.friction b { color: var(--aw-color-text-primary); font-weight: 600; font-family: var(--bench-mono); font-size: 11.5px; }
@media (max-width: 760px) { .chain { grid-template-columns: 1fr; } }
</style>
