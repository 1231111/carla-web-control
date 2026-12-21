<script setup lang="ts">
/** 仿真大屏底部几何 / 动力学常驻区：放大展示关键参数，点击打开右侧抽屉看逐轮全参数。
 * 只展示真实回读与已登记目录数据；没有的数据标注未接入，不造假。 */
import { computed, nextTick, ref, watch } from 'vue'
import { useAppStore } from '../../../app/stores/app'
import { runStateLabels } from '../../closed-loop/models/runtime'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { vehicleModelInfo } from '../../simulation/models/scene'
import { testModes } from '../models/benchTask'
import type { ExecutionMode } from '../../requirements/models/capabilityRegistry'

const props = defineProps<{ mode: ExecutionMode; vehicle: string }>()
const expanded = ref(false)
const detailTrigger = ref<HTMLButtonElement>()
const detailClose = ref<HTMLButtonElement>()
const detailDialog = ref<HTMLElement>()
watch(expanded, async open => {
  await nextTick()
  if (open) detailClose.value?.focus()
  else detailTrigger.value?.focus()
})
function keepFocus(event: KeyboardEvent) {
  if (event.key !== 'Tab') return
  const items = detailDialog.value?.querySelectorAll<HTMLElement>('button:not(:disabled), [tabindex="0"]')
  if (!items?.length) return
  const first = items[0], last = items[items.length - 1]
  if (event.shiftKey && (document.activeElement === first || document.activeElement === detailDialog.value)) { event.preventDefault(); last.focus() }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
}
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
const dynamics = computed(() => {
  const value = readback.value?.dynamics
  return value && typeof value === 'object' ? value : undefined
})
const num = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : undefined
const fmt = (value: unknown, digits: number, unit = '') => {
  const number = num(value)
  return number != null ? number.toFixed(digits) + unit : '未接入'
}
const dim = (value: number | null | undefined) => value != null ? value.toFixed(2) + ' m' : '未接入'
const lengthM = computed(() => num(readback.value?.length_m) ?? catalog.value?.lengthM)
const widthM = computed(() => num(readback.value?.width_m) ?? catalog.value?.widthM)
const heightM = computed(() => num(readback.value?.height_m) ?? catalog.value?.heightM)
const dimensions = computed(() => `${dim(lengthM.value)} × ${dim(widthM.value)} × ${dim(heightM.value)}`)
const wheelbaseTrack = computed(() => {
  const wheelbase = num(readback.value?.wheelbase_m)
  const front = num(readback.value?.front_track_m)
  const rear = num(readback.value?.rear_track_m)
  return wheelbase != null && front != null && rear != null
    ? `${wheelbase.toFixed(2)} / 前 ${front.toFixed(2)} · 后 ${rear.toFixed(2)} m`
    : '未接入'
})
const cgHeight = computed(() => dim(num(readback.value?.cg_height_m)))
const tireRadius = computed(() => fmt(readback.value?.tire_radius_m, 3, ' m'))
const mass = computed(() => {
  const value = num(readback.value?.mass_kg) ?? num(dynamics.value?.mass_kg)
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
const powertrainSummary = computed(() => {
  const torque = num(dynamics.value?.max_torque_nm)
  const rpm = num(dynamics.value?.max_rpm)
  const drag = num(dynamics.value?.drag_coefficient)
  if (torque == null && rpm == null && drag == null) return '未接入'
  return [
    torque != null ? `扭矩 ${torque.toFixed(0)} N·m` : null,
    rpm != null ? `转速 ${rpm.toFixed(0)}` : null,
    drag != null ? `风阻 ${drag.toFixed(2)}` : null,
  ].filter(Boolean).join(' · ')
})
/** 常驻区紧凑版轮胎/制动/转向，避免六列排版截断；抽屉内仍显示完整口径。 */
const tireBrakeShort = computed(() => {
  const friction = num(readback.value?.tire_friction_multiplier)
  const brake = num(readback.value?.max_brake_torque_nm)
  const steer = num(readback.value?.max_steer_angle_deg)
  if (friction == null && brake == null && steer == null) return '未接入'
  return [
    friction != null ? `因子 ${friction.toFixed(2)}` : null,
    brake != null ? `制动 ${brake.toFixed(0)}` : null,
    steer != null ? `转向 ±${steer.toFixed(0)}°` : null,
  ].filter(Boolean).join(' · ')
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
/** 仪表条单指标：大数字 + 小单位，未接入显示 — 并弱化。 */
const metric = (value: unknown, digits: number) => {
  const n = num(value); return n != null ? n.toFixed(digits) : '—'
}
const mWheelbase = computed(() => metric(readback.value?.wheelbase_m, 2))
const mTrack = computed(() => {
  const f = num(readback.value?.front_track_m), r = num(readback.value?.rear_track_m)
  return f != null && r != null ? `轮距 前 ${f.toFixed(2)} · 后 ${r.toFixed(2)}` : '轮距未接入'
})
const mCg = computed(() => metric(readback.value?.cg_height_m, 2))
const mMass = computed(() => metric(num(readback.value?.mass_kg) ?? num(dynamics.value?.mass_kg), 0))
const mFriction = computed(() => metric(readback.value?.tire_friction_multiplier, 2))
const mBrake = computed(() => metric(readback.value?.max_brake_torque_nm, 0))
const mSteer = computed(() => metric(readback.value?.max_steer_angle_deg, 0))
const mTorque = computed(() => metric(dynamics.value?.max_torque_nm, 0))
const mDrag = computed(() => metric(dynamics.value?.drag_coefficient, 2))
const wsLabel = computed(() => ({
  open: '实时通道已连接', connecting: '实时通道连接中', reconnecting: '实时通道重连中',
  error: '实时通道异常', idle: '实时通道待核验',
}[live.wsState] || '通道待核验'))
/** 未接入/待核验的值弱化显示，与真实回读数值区分。 */
const dimmed = (value: string) => value.includes('未接入') || value.includes('待核验')
const stripTitle = computed(() => [geometrySource.value, '点击打开几何 / 动力学详细参数抽屉'].join('；'))

const centerOfMass = computed(() => {
  const value = dynamics.value?.center_of_mass_m
  if (!value || typeof value !== 'object') return '未接入'
  const x = num(value.x), y = num(value.y), z = num(value.z)
  return x != null && y != null && z != null
    ? `纵向 ${x.toFixed(3)} · 横向 ${y.toFixed(3)} · 垂向 ${z.toFixed(3)} m` : '未接入'
})
const ratios = (value: unknown) => Array.isArray(value) && value.length
  ? value.map(item => num(item)?.toFixed(2) ?? '未接入').join(' / ') : '未接入'
const curveSummary = (value: unknown, xUnit: string, yUnit: string) => {
  if (!Array.isArray(value) || !value.length) return '未接入'
  const points = value.filter((point): point is [number, number] =>
    Array.isArray(point) && num(point[0]) != null && num(point[1]) != null)
  if (!points.length) return '未接入'
  const peak = Math.max(...points.map(point => point[1]))
  return `${points.length} 点 · ${points[0][0].toFixed(0)}–${points[points.length - 1][0].toFixed(0)} ${xUnit} · 峰值 ${peak.toFixed(1)} ${yUnit}`
}
const switchLabel = (value: unknown) => value === true ? '开' : value === false ? '关' : '未接入'
const wheelNames: Record<string, string> = { FL: '左前轮', FR: '右前轮', RL: '左后轮', RR: '右后轮' }
const wheels = computed(() => {
  const rows = dynamics.value?.wheels
  return Array.isArray(rows) ? rows.filter(row => row && typeof row === 'object') : []
})
const wheelSwitches = (wheel: Record<string, unknown>) => [
  `转向${switchLabel(wheel.steering_enabled)}`,
  `制动${switchLabel(wheel.brake_enabled)}`,
  `驻车${switchLabel(wheel.handbrake_enabled)}`,
  `驱动${switchLabel(wheel.engine_enabled)}`,
  `防抱死${switchLabel(wheel.abs_enabled)}`,
  `牵引力${switchLabel(wheel.traction_control_enabled)}`,
].join(' · ')
</script>

<template>
  <section class="status-panel" aria-label="车辆几何、动力档案与运行状态" data-testid="bench-status-panel">
    <button ref="detailTrigger" type="button" class="strip" data-testid="status-strip" :aria-expanded="expanded"
      :title="stripTitle" @click="expanded = !expanded">
      <span class="identity">
        <b>{{ vehicle }}</b>
        <i :class="{ dim: dimmed(dimensions) }">{{ dimensions }}</i>
        <em :class="{ warn: !bound }"><u />{{ bound ? '动力档案已绑定' : '动力档案未绑定' }}</em>
      </span>
      <span class="metrics" aria-label="几何与动力学关键指标">
        <span class="metric"><small>轴距 / 前后轮距</small><b :class="{ dim: mWheelbase === '—' }">{{ mWheelbase }}<u>m</u></b><i>{{ mTrack }}</i></span>
        <span class="metric"><small>质心高度</small><b :class="{ dim: mCg === '—' }">{{ mCg }}<u>m</u></b><i>轮胎半径 {{ tireRadius }}</i></span>
        <span class="metric"><small>试验质量</small><b :class="{ dim: mMass === '—' }">{{ mMass }}<u>kg</u></b><i>引擎回读</i></span>
        <span class="metric"><small>轮胎因子</small><b :class="{ dim: mFriction === '—' }">{{ mFriction }}</b><i>路面 μ 等效换算</i></span>
        <span class="metric"><small>制动力矩</small><b :class="{ dim: mBrake === '—' }">{{ mBrake }}<u>N·m</u></b><i>单轮最大</i></span>
        <span class="metric"><small>最大转向</small><b :class="{ dim: mSteer === '—' }">±{{ mSteer }}<u>°</u></b><i>前轮</i></span>
        <span class="metric"><small>动力输出 · 扭矩</small><b :class="{ dim: mTorque === '—' }">{{ mTorque }}<u>N·m</u></b><i>风阻 {{ mDrag }} · 主减 {{ fmt(dynamics?.final_ratio, 2) }}</i></span>
      </span>
      <span class="runstate">
        <small>运行状态</small>
        <b>{{ testModes[mode] }}</b>
        <i>{{ runState }} · 参与者 {{ participants ?? '—' }}</i>
      </span>
      <span class="more">详细参数<span>›</span></span>
    </button>
    <Teleport to="body">
    <div v-if="expanded" class="drawer-overlay" data-testid="status-detail-dialog" @click.self="expanded = false"
      @keydown.esc.prevent.stop="expanded = false" @keydown="keepFocus">
    <section ref="detailDialog" class="detail-drawer" role="dialog" aria-modal="true" tabindex="-1"
      aria-label="车辆几何与动力学详细参数" aria-labelledby="bench-parameters-title">
      <header class="drawer-head">
        <div><span class="drawer-kicker">车辆参数 · 只读</span><h2 id="bench-parameters-title">几何与动力学详细参数</h2></div>
        <button ref="detailClose" type="button" class="drawer-close" aria-label="关闭详细参数" @click="expanded = false">×</button>
      </header>
      <div class="drawer-context">
        <div class="context-vehicle"><strong>{{ vehicle }}</strong><span>{{ dimensions }}</span></div>
        <span class="binding-state" :class="{ unbound: !bound }">{{ bound ? '动力档案已绑定' : '动力档案未绑定' }}</span>
        <p>{{ geometrySource }}</p>
      </div>
      <div class="detail" tabindex="0" role="region" aria-label="车辆参数内容">
        <article class="geometry-section">
          <header>车辆几何</header>
          <dl>
            <div><dt>车型</dt><dd>{{ vehicle }}</dd></div>
            <div><dt>车辆类别</dt><dd :class="{ dim: !ego?.type }" :title="ego?.type || undefined">{{ ego?.type === 'vehicle.nissan.patrol' ? '越野型多用途车' : ego?.type ? '纯电轿车' : '未接入' }}</dd></div>
            <div><dt>车长 × 车宽 × 车高</dt><dd :class="{ dim: dimmed(dimensions) }">{{ dimensions }}</dd></div>
            <div><dt>轴距 / 轮距</dt><dd :class="{ dim: dimmed(wheelbaseTrack) }">{{ wheelbaseTrack }}</dd></div>
            <div><dt>质心高度</dt><dd :class="{ dim: dimmed(cgHeight) }">{{ cgHeight }}</dd></div>
            <div><dt>质心位置</dt><dd :class="{ dim: dimmed(centerOfMass) }">{{ centerOfMass }}</dd></div>
            <div><dt>轮胎半径</dt><dd :class="{ dim: dimmed(tireRadius) }">{{ tireRadius }}</dd></div>
            <div><dt>动力类型</dt><dd :class="{ dim: !catalog?.powertrain }">{{ catalog?.powertrain || '未接入' }}</dd></div>
          </dl>
          <small>几何换资产生效；轴距与轮距由四轮轮心位置计算。</small>
        </article>
        <article class="dynamics-section">
          <header>动力学</header>
          <dl>
            <div><dt>当前档案</dt><dd>{{ app.run?.dynamicsModel || '沿用车辆蓝图（未绑定质量档案）' }}</dd></div>
            <div><dt>试验质量</dt><dd :class="{ dim: dimmed(mass) }">{{ mass }}</dd></div>
            <div><dt>轮胎因子 / 制动 / 转向</dt><dd :class="{ dim: dimmed(tireBrake) }">{{ tireBrake }}</dd></div>
            <div><dt>最大扭矩</dt><dd :class="{ dim: dimmed(fmt(dynamics?.max_torque_nm, 0, ' N·m')) }">{{ fmt(dynamics?.max_torque_nm, 0, ' N·m') }}</dd></div>
            <div><dt>最高转速</dt><dd :class="{ dim: dimmed(fmt(dynamics?.max_rpm, 0, ' 转/分')) }">{{ fmt(dynamics?.max_rpm, 0, ' 转/分') }}</dd></div>
            <div><dt>风阻系数</dt><dd :class="{ dim: dimmed(fmt(dynamics?.drag_coefficient, 3)) }">{{ fmt(dynamics?.drag_coefficient, 3) }}</dd></div>
            <div><dt>主减速比</dt><dd :class="{ dim: dimmed(fmt(dynamics?.final_ratio, 3)) }">{{ fmt(dynamics?.final_ratio, 3) }}</dd></div>
            <div><dt>前进挡齿比</dt><dd :class="{ dim: dimmed(ratios(dynamics?.forward_gear_ratios)) }">{{ ratios(dynamics?.forward_gear_ratios) }}</dd></div>
            <div><dt>倒挡齿比</dt><dd :class="{ dim: dimmed(ratios(dynamics?.reverse_gear_ratios)) }">{{ ratios(dynamics?.reverse_gear_ratios) }}</dd></div>
            <div><dt>自动换挡</dt><dd :class="{ dim: dimmed(switchLabel(dynamics?.use_automatic_gears)) }">{{ switchLabel(dynamics?.use_automatic_gears) }}</dd></div>
            <div><dt>换挡时间</dt><dd :class="{ dim: dimmed(fmt(dynamics?.gear_change_time_s, 2, ' 秒')) }">{{ fmt(dynamics?.gear_change_time_s, 2, ' 秒') }}</dd></div>
            <div><dt>转动惯量系数</dt><dd :class="{ dim: dimmed(fmt(dynamics?.rev_up_moi, 3)) }">{{ fmt(dynamics?.rev_up_moi, 3) }}</dd></div>
            <div><dt>扭矩曲线</dt><dd :class="{ dim: dimmed(curveSummary(dynamics?.torque_curve, '转/分', 'N·m')) }">{{ curveSummary(dynamics?.torque_curve, '转/分', 'N·m') }}</dd></div>
            <div><dt>转向曲线</dt><dd :class="{ dim: dimmed(curveSummary(dynamics?.steering_curve, 'km/h', '倍')) }">{{ curveSummary(dynamics?.steering_curve, 'km/h', '倍') }}</dd></div>
            <div><dt>路面摩擦 μ</dt><dd class="dim">等效换算逐轮写入 · 当前会话回读未接入</dd></div>
            <div><dt>生效方式</dt><dd>质量运行时直接生效 · 几何换资产生效</dd></div>
          </dl>
          <small>在视口底部悬浮槽位「动力学」弹层内配置，应用后绑定任务草稿并在此同步。</small>
        </article>
        <article class="wide">
          <header>逐轮参数</header>
          <div v-if="wheels.length" class="wheel-table-wrap" tabindex="0" role="region" aria-label="逐轮参数表，可横向滚动">
            <table class="wheel-table" aria-label="逐轮动力学参数">
              <thead><tr>
                <th>车轮</th><th>摩擦因子</th><th>半径</th><th>宽度</th><th>最大转向角</th>
                <th>最大制动力矩</th><th>驻车制动力矩</th><th>侧偏刚度</th><th>弹簧刚度</th><th>悬架阻尼比</th><th>功能开关</th>
              </tr></thead>
              <tbody>
                <tr v-for="wheel in wheels" :key="String(wheel.position)">
                  <th scope="row">{{ wheelNames[String(wheel.position)] || '车轮' }}</th>
                  <td>{{ fmt(wheel.friction_multiplier, 2) }}</td>
                  <td>{{ fmt(wheel.radius_m, 3, ' m') }}</td>
                  <td>{{ fmt(wheel.wheel_width_m, 3, ' m') }}</td>
                  <td>{{ fmt(wheel.max_steer_angle_deg, 1, '°') }}</td>
                  <td>{{ fmt(wheel.max_brake_torque_nm, 0, ' N·m') }}</td>
                  <td>{{ fmt(wheel.max_handbrake_torque_nm, 0, ' N·m') }}</td>
                  <td>{{ fmt(wheel.cornering_stiffness, 0) }}</td>
                  <td>{{ fmt(wheel.spring_rate, 0) }}</td>
                  <td>{{ fmt(wheel.suspension_damping_ratio, 2) }}</td>
                  <td class="switches">{{ wheelSwitches(wheel) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-else class="empty">逐轮参数未接入：连接真实引擎并创建自车后显示四轮回读。</p>
          <small>侧偏刚度、弹簧刚度、悬架阻尼比与轮胎宽度为蓝图只读回读。</small>
        </article>
        <article>
          <header>运行状态</header>
          <dl>
            <div><dt>模式</dt><dd>{{ testModes[mode] }}</dd></div>
            <div><dt>Run 状态</dt><dd :class="{ dim: dimmed(runState) }">{{ runState }}</dd></div>
            <div><dt>引擎连接</dt><dd>{{ live.connected ? '已连接' : '未连接' }} · {{ wsLabel }}</dd></div>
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
/* 底部遥测仪表条：毛玻璃一体，身份 + 大数字指标 + 运行状态，无卡片无边框。
   按条自身宽度响应（容器查询），不按视口：侧栏占宽时视口断点会误判导致挤压竖排。 */
.status-panel { margin: 0; width: 100%; min-width: 0; container: bench-status / inline-size; }
.strip { display: grid; grid-template-columns: 196px minmax(0, 1fr) 168px auto;
  align-items: stretch; gap: 0; width: 100%; min-width: 0;
  box-sizing: border-box; padding: 10px 6px 8px;
  border: 0; background: transparent; cursor: pointer; text-align: left; color: inherit; }
.strip i, .strip em, .strip u { font-style: normal; }
.identity { display: grid; align-content: center; gap: 3px; min-width: 0; padding-right: 16px; }
.identity b { font-size: 17px; font-weight: 700; letter-spacing: .02em; color: var(--aw-color-text-primary);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.identity i { font-style: normal; font: 12px var(--bench-mono, monospace); color: var(--bench-muted);
  font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.identity i.dim { color: var(--bench-faint); }
.identity em { display: inline-flex; align-items: center; gap: 6px; font-style: normal; font-size: 11.5px;
  font-weight: 600; color: var(--aw-color-primary); }
.identity em u { width: 7px; height: 7px; border-radius: 50%; background: var(--aw-color-primary);
  box-shadow: 0 0 8px color-mix(in srgb, var(--aw-color-primary) 70%, transparent); text-decoration: none; }
.identity em.warn { color: var(--bench-muted); }
.identity em.warn u { background: var(--aw-color-warning, #e8b34b); box-shadow: none; }
.metrics { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); min-width: 0; }
.metric { display: grid; align-content: center; gap: 2px; padding: 2px 10px; min-width: 0;
  flex: 1 1 0; overflow: hidden; box-sizing: border-box;
  box-shadow: inset 1px 0 0 color-mix(in srgb, var(--bench-muted) 16%, transparent); }
.metric small, .runstate small { font-size: 10.5px; font-weight: 600; letter-spacing: .14em;
  margin: 0; line-height: 1.4; color: var(--bench-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.metric b { font: 650 20px/1.25 var(--bench-mono, monospace); letter-spacing: -.01em;
  color: var(--aw-color-text-primary); font-variant-numeric: tabular-nums; white-space: nowrap; }
.metric b u { margin-left: 4px; font-size: 11px; font-weight: 500; letter-spacing: .04em;
  color: var(--bench-faint); text-decoration: none; }
.metric b.dim { color: var(--bench-faint); }
.metric i, .runstate i { font-style: normal; font-size: 11px; color: var(--bench-muted);
  font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.runstate { display: grid; align-content: center; gap: 2px; min-width: 0; padding: 2px 12px;
  box-shadow: inset 1px 0 0 color-mix(in srgb, var(--bench-muted) 16%, transparent); }
.runstate b { font-size: 15px; font-weight: 700; color: var(--aw-color-text-primary); white-space: nowrap; }
.more { align-self: center; display: inline-flex; align-items: center; gap: 4px;
  padding: 7px 13px; border-radius: 999px; font-size: 12.5px; font-weight: 650; color: var(--bench-muted);
  background: var(--glass-bg-soft); backdrop-filter: blur(8px); white-space: nowrap;
  transition: color .18s ease, background .18s ease; }
.more span { font-size: 15px; line-height: 1; transition: transform .18s ease; }
.strip:hover .more { color: var(--aw-color-primary); }
.strip:hover .more span { transform: translateX(2px); }
/* 侧栏或检查面板占宽时，指标独占下一行，保留可读的数值宽度。 */
@container bench-status (max-width: 1380px) {
  .strip { grid-template-columns: minmax(0, 1fr) auto auto; row-gap: 12px; }
  .identity { display: flex; flex-wrap: wrap; align-content: center; align-items: center; gap: 4px 12px; }
  .identity b { font-size: 15px; }
  .identity i { font-size: 11px; }
  .metrics { grid-column: 1 / -1; grid-row: 2; }
  .metric:first-child { box-shadow: none; padding-left: 0; }
  .metric:last-child { padding-right: 0; }
  .runstate { grid-column: 2; grid-row: 1; display: flex; flex-wrap: wrap; align-items: center; gap: 2px 8px; }
  .runstate small { flex-basis: 100%; }
  .runstate b { font-size: 12px; }
  .more { grid-column: 3; grid-row: 1; }
}
@container bench-status (max-width: 680px) {
  .strip { grid-template-columns: minmax(0, 1fr) auto; gap: 10px 8px; }
  .identity { display: grid; gap: 3px; }
  .runstate { grid-column: 1 / -1; grid-row: 2; box-shadow: none; padding: 0; }
  .runstate small { flex-basis: auto; margin: 0; }
  .metrics { grid-row: 3; grid-template-columns: repeat(4, minmax(0, 1fr)); row-gap: 12px; }
  .metric { padding-inline: 8px; }
  .metric:nth-child(5) { box-shadow: none; padding-left: 0; }
  .more { grid-column: 2; }
}
@container bench-status (max-width: 420px) {
  .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .metric:nth-child(odd) { box-shadow: none; padding-left: 0; }
  .metric b { font-size: 19px; }
}
.strip:focus-visible { outline: 2px solid var(--aw-color-primary); outline-offset: 2px; border-radius: 8px; }
.drawer-overlay { --parameter-line: color-mix(in srgb, var(--aw-color-text-secondary) 16%, transparent);
  position: fixed; inset: 0; z-index: 60; display: flex; justify-content: flex-end; padding: 12px;
  background: color-mix(in srgb, var(--aw-color-background) 52%, transparent); backdrop-filter: blur(6px); }
.drawer-overlay, .drawer-overlay * { box-sizing: border-box; }
.detail-drawer { display: flex; flex-direction: column; width: min(1080px, 100%); height: 100%; min-width: 0;
  overflow: hidden; border-radius: 18px; color: var(--aw-color-text-primary); background: var(--aw-color-panel);
  font: 13px/1.6 "Noto Sans SC", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
  box-shadow: var(--glass-highlight), var(--glass-shadow); }
.drawer-head { display: flex; flex: none; align-items: flex-start; gap: 20px; padding: 22px 26px 16px; }
.drawer-head h2 { margin: 4px 0 0; font-size: 21px; line-height: 1.4; font-weight: 650; letter-spacing: .02em; }
.drawer-kicker { color: var(--aw-color-primary); font-size: 11px; font-weight: 600; letter-spacing: .12em; }
.drawer-close { display: grid; place-items: center; flex: none; width: 36px; height: 36px; margin-left: auto;
  padding: 0; border: 0; border-radius: 10px; background: var(--bench-surface-3); cursor: pointer;
  font: 26px/1 system-ui, sans-serif; color: var(--aw-color-text-secondary); }
.drawer-close:hover { color: var(--aw-color-primary); background: var(--bench-accent-dim); }
.drawer-context { display: flex; flex: none; align-items: center; flex-wrap: wrap; gap: 8px 16px;
  margin: 0 26px 18px; padding: 14px 16px; border-radius: 10px; background: var(--bench-surface-2); }
.context-vehicle { display: flex; align-items: baseline; flex-wrap: wrap; gap: 4px 14px; min-width: 0; }
.context-vehicle strong { font-size: 15px; font-weight: 650; }
.context-vehicle span { font: 12px/1.6 var(--bench-mono, monospace); color: var(--aw-color-text-secondary); }
.binding-state { margin-left: auto; padding: 3px 9px; border-radius: 6px; font-size: 11px;
  color: var(--aw-color-primary); background: var(--bench-accent-dim); white-space: nowrap; }
.binding-state.unbound { color: var(--aw-color-text-secondary);
  background: color-mix(in srgb, var(--aw-color-warning) 12%, transparent); }
.drawer-context p { flex-basis: 100%; margin: 0; font-size: 11px; color: var(--aw-color-text-secondary); overflow-wrap: anywhere; }
.detail { display: grid; grid-template-columns: minmax(0, 1fr); align-content: start; gap: 24px; min-height: 0;
  overflow: auto; padding: 0 26px 26px; scrollbar-width: thin; scrollbar-color: var(--bench-muted) transparent; }
.detail article { min-width: 0; padding-top: 18px; border-top: 1px solid var(--parameter-line); }
.detail article > header { display: flex; align-items: center; gap: 10px; margin-bottom: 8px;
  font-size: 14px; font-weight: 650; color: var(--aw-color-text-primary); }
.detail article > header::before { content: ""; width: 3px; height: 13px; border-radius: 2px; background: var(--aw-color-primary); }
.detail dl { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 30px; margin: 0; }
.detail dl > div { display: grid; grid-template-columns: minmax(105px, .8fr) minmax(0, 1.2fr);
  align-items: baseline; gap: 10px; padding: 10px 0; border-bottom: 1px solid var(--parameter-line); }
.detail dt { margin: 0; color: var(--aw-color-text-secondary); font-size: 12px; }
.detail dd { margin: 0; min-width: 0; text-align: right; font-size: 13px; font-weight: 550;
  font-variant-numeric: tabular-nums; color: var(--aw-color-text-primary); overflow-wrap: anywhere; }
.detail dd.dim { color: var(--bench-muted); font-weight: 400; }
.detail .dynamics-section dl > div:first-child, .detail .dynamics-section dl > div:last-child { grid-column: 1 / -1; }
.detail article > small { display: block; margin-top: 10px; font-size: 11px; color: var(--aw-color-text-secondary); line-height: 1.7; }
.wheel-table-wrap { overflow: auto; border-radius: 9px; border: 1px solid var(--parameter-line);
  scrollbar-width: thin; scrollbar-color: var(--bench-muted) transparent; }
.wheel-table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 12px; font-variant-numeric: tabular-nums; }
.wheel-table th, .wheel-table td { padding: 11px 14px; text-align: right; white-space: nowrap;
  border-bottom: 1px solid var(--parameter-line); }
.wheel-table thead th { background: var(--bench-surface-2); color: var(--aw-color-text-secondary); font-weight: 550; font-size: 11px; }
.wheel-table th:first-child { position: sticky; left: 0; z-index: 1; min-width: 85px; text-align: left; }
.wheel-table tbody th { background: var(--aw-color-panel); color: var(--aw-color-text-primary); font-weight: 600; }
.wheel-table tbody tr:nth-child(even) td { background: color-mix(in srgb, var(--aw-color-text-secondary) 4%, transparent); }
.wheel-table tbody tr:hover :is(th, td) { background: var(--bench-accent-dim); }
.wheel-table tbody tr:hover th { background: color-mix(in srgb, var(--aw-color-primary) 12%, var(--aw-color-panel)); }
.wheel-table tbody tr:last-child :is(th, td) { border-bottom: 0; }
.wheel-table td.switches { text-align: left; color: var(--aw-color-text-secondary); font-size: 11px;
  white-space: normal; min-width: 250px; line-height: 1.7; }
.detail .empty { margin: 0; padding: 18px; border-radius: 9px; background: var(--bench-surface-2);
  font-size: 12px; color: var(--aw-color-text-secondary); }
.drawer-overlay :is(button, [tabindex="0"]):focus-visible { outline: 2px solid var(--aw-color-primary); outline-offset: -2px; }
@media (max-width: 720px) {
  .drawer-overlay { padding: 0; }
  .detail-drawer { border-radius: 0; }
  .drawer-head { padding: 18px 18px 14px; }
  .drawer-head h2 { font-size: 18px; }
  .drawer-context { margin: 0 18px 16px; }
  .binding-state { margin-left: 0; }
  .detail { padding: 0 18px 22px; }
  .detail dl { grid-template-columns: minmax(0, 1fr); }
}
</style>
