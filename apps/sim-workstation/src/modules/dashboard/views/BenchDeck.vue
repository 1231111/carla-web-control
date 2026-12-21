<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../../../api'
import { capabilityLabels, type CapabilityRegistry, type ExecutionMode } from '../../requirements/models/capabilityRegistry'
import { testModes } from '../models/benchTask'
import BenchTaskComposer from './BenchTaskComposer.vue'
import FleetTaskComposer from '../../cloud-control/views/FleetTaskComposer.vue'
import BenchIcon from '../../../app/layout/BenchIcon.vue'
import { useAppStore } from '../../../app/stores/app'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { SENSOR_TITLES } from '../../live-engine/models/presentation/sensorCards'

const props = defineProps<{ vehicle: string; map: string; model: string }>()
const emit = defineEmits<{ 'mode-change': [mode: ExecutionMode] }>()
const app = useAppStore()
const live = useLiveEngineStore()
const route = useRoute()
const mode = ref<ExecutionMode>(route.query.mode === 'multi-vut' ? 'multi-vut' : 'single-ai')
const registry = shallowRef<CapabilityRegistry>()
const availability = computed(() => registry.value?.modes.find(row => row.id === mode.value))
const composer = ref<InstanceType<typeof BenchTaskComposer> | InstanceType<typeof FleetTaskComposer>>()
watch(mode, value => emit('mode-change', value), { immediate: true })
watch(() => route.query.mode, value => {
  if (!composer.value?.locked) mode.value = value === 'multi-vut' ? 'multi-vut' : 'single-ai'
})
watch([() => route.query.taskId, registry, () => route.query.mode], ([id, value]) => {
  if (typeof id !== 'string' || !id || !value || !composer.value || composer.value.locked) return
  void composer.value.restoreTask(id, value.sha256)
}, { flush: 'post' })
const loading = ref(false)
const controller = new AbortController()
async function refresh() {
  if (loading.value) return
  loading.value = true
  try { registry.value = await api.capabilityRegistry(controller.signal) }
  catch { registry.value = undefined }
  finally { loading.value = false }
}
onMounted(refresh)
onBeforeUnmount(() => controller.abort())
const cards = computed(() => {
  const ego = live.status?.connected && live.status.ego
  const sensors = live.telemetry?.sensors
  const channels = ego && sensors ? SENSOR_TITLES.filter(([key]) => sensors[key]?.parent_id === ego.id && sensors[key].sensor_id != null) : null
  if (mode.value === 'multi-vut') {
    return [
      { title: '车辆', icon: 'car', value: '4 辆 VUT', detail: '轿车与 SUV' },
      { title: '场景', icon: 'scene', value: '隔离空世界', detail: '同场交通 · 模板' },
      { title: '算法模型', icon: 'cpu', value: '云端协同', detail: '调度策略版本' },
      { title: '传感器', icon: 'activity', value: '车辆状态', detail: '原生 BSM 数据源' },
      { title: '环境', icon: 'weather', value: '沿用世界天气', detail: '天气摩擦未写入引擎' },
      { title: '动力学', icon: 'bolt', value: '每车绑定档案', detail: '四车各自冻结动力学版本' },
      { title: '评价目标', icon: 'shield', value: '协同回执', detail: '固定评价规则' },
      { title: '云控', icon: 'data', value: '自建云控', detail: 'BSM · 调度与告警' },
    ].map(row => ({ ...row, message: row.detail, to: 'cloud-control' }))
  }
  return [
    { title: '车辆', icon: 'car', value: props.vehicle, detail: ego ? '自车 #' + ego.id : '车辆资源',
      message: '在本弹层选择车辆档案版本；几何参数见大屏常驻仪表区。', to: 'vehicles' },
    { title: '场景', icon: 'scene', value: props.map, detail: '场景库 · 同场交通',
      message: '在本弹层选择场景与已校验版本；场景编辑在左侧「准备考题」。', to: 'scenarios' },
    { title: '算法模型', icon: 'cpu', value: props.model, detail: '模型版本 · 输入输出',
      message: '在本弹层选择已注册算法版本并绑定任务。注册模型不代表已接入引擎。', to: 'algorithms' },
    { title: '传感器', icon: 'activity', value: channels ? channels.length + ' 路传感器' : '传感器配置', detail: '查看参数 · 故障注入',
      message: channels?.length ? '遥测中匹配自车的通道有 ' + channels.map(c => c[2]).join('、') + '。数据时效见运行监控。' : '在本弹层选择传感器套件并核对参数；故障注入也在此配置。', to: 'sensors' },
    { title: '环境', icon: 'weather', value: '沿用世界天气', detail: '天气摩擦未写入引擎',
      message: '天气与路面摩擦目前只能存档案、不会写进引擎，运行时沿用场景采集时的世界天气。', to: 'environments' },
    { title: '动力学', icon: 'bolt', value: app.run?.dynamicsModel || '质量档案', detail: '工作站内配置 · 不跳页',
      message: '在仿真工作站弹层内配置动力学参数并冻结绑定档案版本；正式任务必须绑定，参数标注来源与生效方式。', to: 'vehicles', slot: 'dynamics' },
    { title: '评价目标', icon: 'shield', value: '测评规则', detail: '指标 · 阈值',
      message: '选择测评规则版本，核对公式、阈值和数据来源。', to: 'evaluation-rules' },
  ]
})
</script>

<template>
  <section aria-label="仿真配置" class="deck" :class="{ multi: mode === 'multi-vut' }" data-testid="bench-deck">
    <div class="mode">
      <select v-model="mode" aria-label="测试模式" :disabled="composer?.locked">
        <option v-for="(label, id) in testModes" :key="id" :value="id">{{ label }}</option>
      </select>
      <span v-if="availability" class="capability" :title="capabilityLabels[availability.status] + ' · ' + availability.reason">{{ capabilityLabels[availability.status] }}</span>
      <span v-else class="capability" :title="loading ? '正在读取能力注册表' : '能力注册表不可用，已禁止写入'">{{ loading ? '读取能力…' : '能力不可用' }}</span>
      <button v-if="!availability && !loading" type="button" class="refresh-link" @click="refresh">重读</button>
      <button v-if="mode !== 'hil'" type="button" class="traffic-link" aria-haspopup="dialog" aria-label="同场交通模板"
        title="同场交通 · 场景模板" @click="composer?.open(cards.length)">同场交通</button>
      <button type="button" class="config-link" aria-haspopup="dialog" @click="composer?.open()">{{ composer?.summary || '配置测试任务' }}</button>
    </div>
    <span class="divider" aria-hidden="true" />
    <button v-for="(card, index) in cards" :key="card.title" type="button" aria-haspopup="dialog"
      :class="{ muted: /未接入|暂无|待核验|未绑定/.test(card.value) }"
      :aria-label="'配置' + card.title" :title="card.title + '：' + card.value + ' · ' + card.detail" @click="composer?.open(index)">
      <BenchIcon :name="card.icon" width="14" height="14" /><span class="slot-title">{{ card.title }}</span><strong>{{ card.value }}</strong>
    </button>
    <FleetTaskComposer v-if="mode === 'multi-vut'" ref="composer" :registry="registry" />
    <BenchTaskComposer v-else ref="composer" :mode="mode" :registry="registry" :cards="cards" />
  </section>
</template>

<style scoped>
/* 配置槽位：一行悬浮磨砂条（52px），左侧动作区、右侧七槽位，无边框；
   能力状态只留小字，完整说明在悬停提示。窄屏横向滚动，不换行压视口。 */
.deck { position: absolute; left: 14px; right: 14px; bottom: 12px; z-index: 6;
  display: flex; flex-wrap: nowrap; align-items: center; gap: 18px; height: 52px; padding: 0 16px;
  overflow-x: auto; overflow-y: hidden; scrollbar-width: none;
  border-radius: 14px; background: var(--glass-bg-strong);
  backdrop-filter: blur(16px) saturate(1.45);
  box-shadow: var(--glass-highlight), 0 18px 44px rgb(0 0 0 / 48%); }
.deck::-webkit-scrollbar { display: none; }
@supports not (backdrop-filter: blur(1px)) {
  .deck { background: var(--glass-bg-strong); }
}
.mode { display: contents; }
.mode select { order: -5; flex: none; }
.mode .capability { order: -4; flex: none; color: var(--bench-muted); font-size: 11px; white-space: nowrap; }
.mode .refresh-link { order: -3; }
.mode .traffic-link { order: -2; }
.mode .config-link { order: -1; max-width: 200px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.divider { order: 0; flex: none; width: 1px; height: 22px; background: var(--bench-surface-3); }
.mode select, .mode button { flex: none; padding: 2px 0; border: 0; background: transparent; font-size: 12.5px;
  color: var(--aw-color-text-primary); cursor: pointer; white-space: nowrap; }
.mode select { font-weight: 650; }
.mode select option { color: #111; }
.mode button { color: var(--aw-color-primary); font-weight: 600; }
.mode .traffic-link { color: var(--aw-color-info); font-size: 11.5px; font-weight: 550; }
.mode .refresh-link { font-size: 11.5px; }
.mode button:hover { text-decoration: underline; text-underline-offset: 4px; }
.deck > button { order: 1; flex: none; display: inline-flex; align-items: baseline; gap: 6px; padding: 2px 0; cursor: pointer;
  background: transparent; border: 0; color: var(--aw-color-text-secondary); font-size: 12.5px; }
.deck > button svg { align-self: center; color: var(--aw-color-primary); opacity: .85; }
.deck > button .slot-title { color: var(--bench-muted); font-size: 11px; letter-spacing: .06em; white-space: nowrap; }
.deck > button strong { color: var(--aw-color-text-primary); font-size: 13px; font-weight: 650;
  white-space: nowrap; }
.deck > button.muted strong { color: var(--bench-muted); font-weight: 550; }
.deck > button.muted svg { color: var(--bench-muted); }
.deck > button:hover strong, .deck > button:hover .slot-title { color: var(--aw-color-primary); }
@media (prefers-reduced-motion: reduce) { .deck { scroll-behavior: auto; } }
</style>
