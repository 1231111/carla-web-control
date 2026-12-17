<script setup lang="ts">
/** 仿真大屏常驻仪表区：车辆几何 / 动力档案 / 运行状态。
 * 只展示真实回读与已登记目录数据；没有的数据标注未接入，不造假。 */
import { computed, ref } from 'vue'
import { useAppStore } from '../../../app/stores/app'
import { runStateLabels } from '../../closed-loop/models/runtime'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { vehicleModelInfo } from '../../simulation/models/scene'
import { testModes } from '../models/benchTask'
import type { ExecutionMode } from '../../requirements/models/capabilityRegistry'

const props = defineProps<{ mode: ExecutionMode; vehicle: string }>()
const expanded = ref(false)
const app = useAppStore()
const live = useLiveEngineStore()

const ego = computed(() => live.status?.connected ? live.status.ego : undefined)
const modelId = computed(() => ego.value?.type === 'vehicle.tesla.model3' ? 'tesla-model3' : undefined)
const catalog = computed(() => modelId.value ? vehicleModelInfo(modelId.value) : undefined)
/** 引擎回读几何（后端读物理控制/包围盒，2 秒缓存）；无活动车辆时为 undefined。 */
const readback = computed(() => {
  const value = ego.value?.geometry
  return value && typeof value === 'object' ? value : undefined
})
const num = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : undefined
const dim = (value: number | null | undefined) => value != null ? value.toFixed(2) + ' m' : '未接入'
const lengthM = computed(() => num(readback.value?.length_m) ?? catalog.value?.lengthM)
const widthM = computed(() => num(readback.value?.width_m) ?? catalog.value?.widthM)
const heightM = computed(() => num(readback.value?.height_m) ?? catalog.value?.heightM)
const wheelbaseTrack = computed(() => {
  const wheelbase = num(readback.value?.wheelbase_m)
  const front = num(readback.value?.front_track_m)
  const rear = num(readback.value?.rear_track_m)
  return wheelbase != null && front != null && rear != null
    ? `${wheelbase.toFixed(2)} / 前 ${front.toFixed(2)} · 后 ${rear.toFixed(2)} m`
    : '未接入'
})
const cgHeight = computed(() => dim(num(readback.value?.cg_height_m)))
const mass = computed(() => {
  const value = num(readback.value?.mass_kg)
  return value != null ? value.toFixed(0) + ' kg（引擎回读）' : '见动力学槽位配置'
})
const tireBrake = computed(() => {
  const friction = num(readback.value?.tire_friction_multiplier)
  const brake = num(readback.value?.max_brake_torque_nm)
  const steer = num(readback.value?.max_steer_angle_deg)
  if (friction == null && brake == null && steer == null) return '未接入（只读核验）'
  const parts = [
    friction != null ? `轮胎因子 ${friction.toFixed(2)}` : null,
    brake != null ? `制动 ${brake.toFixed(0)} N·m` : null,
    steer != null ? `转向 ±${steer.toFixed(0)}°` : null,
  ].filter(Boolean)
  return parts.join(' · ') + '（只读核验）'
})
const geometrySource = computed(() => readback.value
  ? `几何来源：引擎回读${readback.value.frame_id != null ? ' · 帧 #' + readback.value.frame_id : ''} · 轴距轮距由四轮轮心计算`
  : catalog.value ? '尺寸来源：' + catalog.value.source : '几何参数随车辆资产登记，当前车型未登记尺寸')
const speed = computed(() => {
  const value = ego.value?.speed_kmh
  return typeof value === 'number' ? value.toFixed(1) + ' km/h' : '未接入'
})
const simTime = computed(() => {
  const value = live.actorsFeed?.simulation_time
  return typeof value === 'number' ? value.toFixed(2) + ' s' : '未接入'
})
const participants = computed(() => Array.isArray(live.actors) ? live.actors.length : live.status?.actors?.length)
const runState = computed(() => app.runState === 'idle' ? '无活动 Run'
  : app.runState ? runStateLabels[app.runState] : '待核验')
const bound = computed(() => !!app.run?.dynamicsModel)
/** 未接入/待核验的值弱化显示，与真实回读数值区分。 */
const dimmed = (value: string) => value.includes('未接入') || value.includes('待核验')
const stripTitle = computed(() => [geometrySource.value, '点击展开几何 / 动力档案 / 运行状态详情'].join('；'))
</script>

<template>
  <section class="status-panel" aria-label="车辆几何、动力档案与运行状态" data-testid="bench-status-panel">
    <button type="button" class="strip" data-testid="status-strip" :aria-expanded="expanded"
      :title="stripTitle" @click="expanded = !expanded">
      <span class="seg"><b>{{ vehicle }}</b><i>轴距 {{ wheelbaseTrack }} · 质心 {{ cgHeight }}</i></span>
      <span class="seg"><b :class="{ warn: !bound }">{{ bound ? '动力档案已绑定' : '动力档案未绑定' }}</b><i>{{ mass }}</i></span>
      <span class="seg"><b>{{ testModes[mode] }}</b><i>{{ runState }} · {{ speed }} · 参与者 {{ participants ?? '未接入' }}</i></span>
      <span class="more">详情弹框 ▸</span>
    </button>
    <Teleport to="body">
    <div v-if="expanded" class="detail-overlay" data-testid="status-detail-dialog" @click.self="expanded = false">
    <section class="detail-dialog" role="dialog" aria-modal="true" aria-label="车辆几何、动力档案与运行状态详情">
      <header class="dialog-head"><strong>车辆与运行详情</strong>
        <button type="button" class="dialog-close" aria-label="关闭详情" @click="expanded = false">×</button></header>
    <div class="detail">
    <article>
      <header>车辆几何系数</header>
      <dl>
        <div><dt>车型</dt><dd>{{ vehicle }}</dd></div>
        <div><dt>车辆类别</dt><dd :class="{ dim: !ego?.type }" :title="ego?.type || undefined">{{ ego?.type === 'vehicle.nissan.patrol' ? '越野型多用途车' : ego?.type ? '纯电轿车' : '未接入' }}</dd></div>
        <div><dt>车长 × 车宽 × 车高</dt><dd :class="{ dim: dimmed(dim(lengthM)) }">{{ dim(lengthM) }} × {{ dim(widthM) }} × {{ dim(heightM) }}</dd></div>
        <div><dt>轴距 / 轮距</dt><dd :class="{ dim: dimmed(wheelbaseTrack) }">{{ wheelbaseTrack }}</dd></div>
        <div><dt>质心高度</dt><dd :class="{ dim: dimmed(cgHeight) }">{{ cgHeight }}</dd></div>
        <div><dt>动力类型</dt><dd :class="{ dim: !catalog?.powertrain }">{{ catalog?.powertrain || '未接入' }}</dd></div>
      </dl>
      <small>{{ geometrySource }}</small>
    </article>
    <article>
      <header>动力档案</header>
      <dl>
        <div><dt>当前档案</dt><dd>{{ app.run?.dynamicsModel || '沿用车辆蓝图（未绑定质量档案）' }}</dd></div>
        <div><dt>试验质量</dt><dd :class="{ dim: dimmed(mass) }">{{ mass }}</dd></div>
        <div><dt>轮胎因子 / 制动 / 转向</dt><dd :class="{ dim: dimmed(tireBrake) }">{{ tireBrake }}</dd></div>
        <div><dt>路面摩擦 μ</dt><dd class="dim">模型层 · 逐轮回读未接入</dd></div>
        <div><dt>生效方式</dt><dd>质量运行时直接生效 · 几何换资产生效</dd></div>
      </dl>
      <small>在视口底部悬浮槽位「动力学」弹层内配置，应用后绑定任务草稿并在此同步。</small>
    </article>
    <article>
      <header>运行状态</header>
      <dl>
        <div><dt>模式</dt><dd>{{ testModes[mode] }}</dd></div>
        <div><dt>Run 状态</dt><dd :class="{ dim: dimmed(runState) }">{{ runState }}</dd></div>
        <div><dt>引擎连接</dt><dd>{{ live.connected ? '已连接' : '未连接' }} · {{ live.wsState || '通道待核验' }}</dd></div>
        <div><dt>帧号 / 仿真时间</dt><dd>#{{ live.status?.connected ? live.status.frame_id ?? '—' : '—' }} · {{ simTime }}</dd></div>
        <div><dt>自车车速</dt><dd :class="{ dim: dimmed(speed) }">{{ speed }}</dd></div>
        <div><dt>参与者数量</dt><dd :class="{ dim: participants == null }">{{ participants ?? '未接入' }}</dd></div>
      </dl>
      <small>遥测来自真实引擎会话；未连接时不显示推算值。</small>
    </article>
    </div>
    </section>
    </div>
    </Teleport>
  </section>
</template>

<style scoped>
/* 常驻三区：三列纯文字排版，无卡片底色块 */
.status-panel { margin: 10px 0 0; }
.strip { display: flex; align-items: baseline; gap: 12px 36px; flex-wrap: wrap; width: 100%;
  padding: 6px 2px; border: 0; background: transparent; cursor: pointer; text-align: left; color: inherit; }
.seg { display: inline-flex; align-items: baseline; gap: 10px; min-width: 0; }
.seg b { font-size: 12.5px; font-weight: 650; color: var(--aw-color-text-primary); white-space: nowrap; }
.seg b.warn { color: var(--aw-color-warning, #e8b34b); }
.seg i { font-style: normal; font: 11.5px var(--bench-mono); color: var(--bench-muted);
  font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.more { margin-left: auto; font-size: 11.5px; color: var(--bench-muted); white-space: nowrap; }
.strip:hover .more { color: var(--aw-color-primary); }
.detail-overlay { position: fixed; inset: 0; z-index: 60; display: grid; place-items: center; padding: 28px;
  background: rgb(20 32 24 / 42%); backdrop-filter: blur(10px) saturate(1.3); }
.detail-dialog { width: min(980px, 100%); max-height: calc(100dvh - 56px); overflow: auto; padding: 20px 26px 24px;
  border-radius: 22px; color: var(--aw-color-text-primary); background: var(--glass-bg-strong);
  backdrop-filter: var(--glass-blur); box-shadow: var(--glass-highlight), var(--glass-shadow); }
.dialog-head { display: flex; align-items: center; margin-bottom: 12px; }
.dialog-head strong { font-size: 15px; letter-spacing: .04em; }
.dialog-close { margin-left: auto; border: 0; background: transparent; cursor: pointer; font-size: 20px;
  color: var(--aw-color-text-secondary); padding: 2px 6px; }
.dialog-close:hover { color: var(--aw-color-primary); }
.detail { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px 44px; margin-top: 8px; }
article { min-width: 0; }
header { font-size: 11.5px; font-weight: 700; letter-spacing: .14em; color: var(--aw-color-primary); margin-bottom: 2px; }
dl { display: grid; gap: 0; margin: 0; }
/* 虚线引导行由 admin-theme 全局规则统一（标签—虚线—值，行高 26px） */
dl div { font-size: 12px; line-height: 1.42; }
dt { color: var(--bench-muted); flex: none; }
dd { margin: 0; max-width: 64%; text-align: right; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  font-family: var(--bench-mono); font-size: 12px; font-variant-numeric: tabular-nums; color: var(--aw-color-text-primary); }
dd.dim { color: var(--bench-faint); }
small { display: block; margin-top: 4px; font-size: 10.5px; color: var(--bench-faint); line-height: 1.55; }
@media (max-width: 980px) { .detail { grid-template-columns: minmax(0, 1fr); } .more { margin-left: 0; } }
</style>
