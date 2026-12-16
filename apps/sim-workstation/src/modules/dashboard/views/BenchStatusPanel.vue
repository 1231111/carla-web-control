<script setup lang="ts">
/** 仿真大屏常驻仪表区：车辆几何 / 动力档案 / 运行状态。
 * 只展示真实回读与已登记目录数据；没有的数据标注未接入，不造假。 */
import { computed } from 'vue'
import { useAppStore } from '../../../app/stores/app'
import { runStateLabels } from '../../closed-loop/models/runtime'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { vehicleModelInfo } from '../../simulation/models/scene'
import { testModes } from '../models/benchTask'
import type { ExecutionMode } from '../../requirements/models/capabilityRegistry'

const props = defineProps<{ mode: ExecutionMode; vehicle: string }>()
const app = useAppStore()
const live = useLiveEngineStore()

const ego = computed(() => live.status?.connected ? live.status.ego : undefined)
const modelId = computed(() => ego.value?.type === 'vehicle.tesla.model3' ? 'tesla-model3' : undefined)
const geometry = computed(() => modelId.value ? vehicleModelInfo(modelId.value) : undefined)
const dim = (value: number | null | undefined) => value != null ? value.toFixed(2) + ' m' : '未接入'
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
</script>

<template>
  <section class="status-panel" aria-label="车辆几何、动力档案与运行状态" data-testid="bench-status-panel">
    <article>
      <header>车辆几何系数</header>
      <dl>
        <div><dt>车型</dt><dd>{{ vehicle }}</dd></div>
        <div><dt>蓝图</dt><dd>{{ ego?.type || '未接入' }}</dd></div>
        <div><dt>车长 × 车宽 × 车高</dt><dd>{{ dim(geometry?.lengthM) }} × {{ dim(geometry?.widthM) }} × {{ dim(geometry?.heightM) }}</dd></div>
        <div><dt>轴距 / 轮距</dt><dd>未接入（换资产生效）</dd></div>
        <div><dt>质心高度</dt><dd>未接入</dd></div>
        <div><dt>动力类型</dt><dd>{{ geometry?.powertrain || '未接入' }}</dd></div>
      </dl>
      <small>{{ geometry ? '尺寸来源：' + geometry.source : '几何参数随车辆资产登记，当前车型未登记尺寸' }}</small>
    </article>
    <article>
      <header>动力档案</header>
      <dl>
        <div><dt>当前档案</dt><dd>{{ app.run?.dynamicsModel || '沿用车辆蓝图（未绑定质量档案）' }}</dd></div>
        <div><dt>试验质量</dt><dd>见动力学槽位配置</dd></div>
        <div><dt>轮胎因子 / 制动 / 动力</dt><dd>未接入（只读核验）</dd></div>
        <div><dt>路面摩擦 μ</dt><dd>模型层 · 逐轮回读未接入</dd></div>
        <div><dt>生效方式</dt><dd>质量运行时直接生效 · 几何换资产生效</dd></div>
      </dl>
      <small>在底部「动力学」槽位弹层内配置，应用后绑定任务草稿并在此同步。</small>
    </article>
    <article>
      <header>运行状态</header>
      <dl>
        <div><dt>模式</dt><dd>{{ testModes[mode] }}</dd></div>
        <div><dt>Run 状态</dt><dd>{{ runState }}</dd></div>
        <div><dt>引擎连接</dt><dd>{{ live.connected ? '已连接' : '未连接' }} · {{ live.wsState || '通道待核验' }}</dd></div>
        <div><dt>帧号 / 仿真时间</dt><dd>#{{ live.status?.connected ? live.status.frame_id ?? '—' : '—' }} · {{ simTime }}</dd></div>
        <div><dt>自车车速</dt><dd>{{ speed }}</dd></div>
        <div><dt>参与者数量</dt><dd>{{ participants ?? '未接入' }}</dd></div>
      </dl>
      <small>遥测来自真实引擎会话；未连接时不显示推算值。</small>
    </article>
  </section>
</template>

<style scoped>
.status-panel { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; margin: 0 8px 8px; }
article { border: 1px solid var(--bench-line); background: #14181a; border-radius: 4px; padding: 7px 12px; min-width: 0; }
header { font-size: 11.5px; font-weight: 700; letter-spacing: .1em; color: var(--aw-color-primary);
  margin-bottom: 7px; padding-bottom: 6px; border-bottom: 1px solid var(--bench-line); }
dl { display: grid; gap: 2px; margin: 0; }
dl div { display: flex; justify-content: space-between; gap: 12px; font-size: 12px; line-height: 1.55; }
dt { color: var(--bench-muted); flex: none; }
dd { margin: 0; text-align: right; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  font-family: var(--bench-mono); font-size: 11.5px; font-variant-numeric: tabular-nums; }
small { display: block; margin-top: 5px; font-size: 10.5px; color: var(--bench-faint); line-height: 1.55; }
@media (max-width: 980px) { .status-panel { grid-template-columns: minmax(0, 1fr); } }
</style>
