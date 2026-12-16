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
      { title: '环境', icon: 'weather', value: '未接入实测', detail: '沿用世界设置' },
      { title: '动力学', icon: 'bolt', value: '原生蓝图', detail: '四车沿用蓝图参数' },
      { title: '评价目标', icon: 'shield', value: '协同回执', detail: '固定评价规则' },
      { title: '云控', icon: 'data', value: '自建云控', detail: 'BSM · 调度与告警' },
    ].map(row => ({ ...row, message: row.detail, to: 'cloud-control' }))
  }
  return [
    { title: '车辆', icon: 'car', value: props.vehicle, detail: ego ? '自车 #' + ego.id : '车辆资源',
      message: '在本弹层选择车辆档案版本；几何参数见大屏常驻仪表区。', to: 'vehicles' },
    { title: '场景', icon: 'scene', value: props.map, detail: '场景库 · 同场交通',
      message: '在本弹层选择场景与已校验版本；场景编辑在虚拟世界编辑模块。', to: 'scenarios' },
    { title: '算法模型', icon: 'cpu', value: props.model, detail: '模型版本 · 输入输出',
      message: '在本弹层选择已注册算法版本并绑定任务。注册模型不代表已接入引擎。', to: 'algorithms' },
    { title: '传感器', icon: 'activity', value: channels ? channels.length + ' 路遥测' : '传感器配置', detail: '参数 · 安装位置',
      message: channels?.length ? '遥测中匹配自车的通道有 ' + channels.map(c => c[2]).join('、') + '。数据时效见运行监控。' : '在本弹层选择传感器套件并核对参数；故障注入也在此配置。', to: 'sensors' },
    { title: '环境', icon: 'weather', value: '未接入实测', detail: '天气 · 路面 μ 配置',
      message: '在本弹层配置天气与路面摩擦 μ。当前会话未提供天气实测值。', to: 'environments' },
    { title: '动力学', icon: 'bolt', value: app.run?.dynamicsModel || '质量档案', detail: '工作站内配置 · 不跳页',
      message: '在仿真工作站弹层内配置动力学参数：质量可写入并绑定任务，其余参数标注来源与生效方式。', to: 'vehicles', slot: 'dynamics' },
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
      <span v-if="availability" :title="availability.reason">{{ capabilityLabels[availability.status] }} · {{ availability.reason }}</span>
      <span v-else>{{ loading ? '正在读取能力注册表' : '能力注册表不可用，已禁止写入' }}</span>
      <button v-if="!availability && !loading" type="button" @click="refresh">重读能力</button>
      <button v-if="mode !== 'hil'" type="button" class="traffic-link" aria-haspopup="dialog" aria-label="同场交通模板"
        @click="composer?.open(cards.length)">同场交通 · 场景模板</button>
      <button type="button" aria-haspopup="dialog" @click="composer?.open()">{{ composer?.summary || '配置测试任务' }}</button>
    </div>
    <button v-for="(card, index) in cards" :key="card.title" type="button" aria-haspopup="dialog"
      :aria-label="'配置' + card.title" :title="card.value + ' · ' + card.detail" @click="composer?.open(index)">
      <span><BenchIcon :name="card.icon" width="13" height="13" />{{ card.title }}<BenchIcon name="settings" width="12" height="12" /></span>
      <strong>{{ card.value }}</strong><small>{{ card.detail }}</small>
    </button>
    <FleetTaskComposer v-if="mode === 'multi-vut'" ref="composer" :registry="registry" />
    <BenchTaskComposer v-else ref="composer" :mode="mode" :registry="registry" :cards="cards" />
  </section>
</template>

<style scoped>
.deck { display: grid; grid-template-columns: repeat(7, minmax(0,1fr)); gap: 6px; }
.deck.multi { grid-template-columns: repeat(8, minmax(0,1fr)); }
.mode { grid-column: 1 / -1; display: flex; align-items: center; gap: 8px; min-width: 0;
  color: var(--bench-muted); font-size: 12px; padding: 2px 2px 0; }
.mode span { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mode select, .mode button { padding: 5px 9px; border: 1px solid var(--bench-edge); border-radius: 4px; font-size: 12px;
  background: var(--bench-inset); color: var(--aw-color-text-primary); min-height: 28px; }
.mode button { color: var(--aw-color-primary); }
.mode .traffic-link { color: var(--aw-color-info); border-color: rgb(83 199 192 / 50%); }
button { position: relative; display: block; padding: 7px 11px 6px; min-height: 62px; text-align: left; cursor: pointer;
  background: linear-gradient(180deg, #1e2326, #171b1d); border: 1px solid var(--bench-edge);
  border-radius: 4px; color: var(--aw-color-text-primary); overflow: hidden;
  transition: border-color .12s, background .12s; }
button::before { content: ''; position: absolute; inset: 0 auto auto 0; width: 100%; height: 2px;
  background: linear-gradient(90deg, var(--aw-color-primary), transparent 68%); opacity: .55; }
button:hover { border-color: rgb(53 208 127 / 60%); background: #1d2823; }
button:hover::before { opacity: 1; }
button span { display: flex; align-items: center; gap: 6px; font: 11px var(--bench-mono);
  letter-spacing: .08em; color: var(--bench-muted); }
button svg:first-child { color: var(--aw-color-primary); }
button svg:last-child { margin-left: auto; color: var(--bench-faint); }
button strong, button small { display: block; white-space: nowrap; text-overflow: ellipsis; overflow: hidden; }
button strong { font-size: 13.5px; line-height: 1.5; margin: 5px 0 2px; }
small { font-size: 11px; color: var(--bench-muted); }
@container (max-width: 980px) { .deck, .deck.multi { grid-template-columns: repeat(4, minmax(0,1fr)); } }
@container (max-width: 560px) { .deck, .deck.multi { grid-template-columns: repeat(2, minmax(0,1fr)); } .mode { flex-wrap: wrap; } }
</style>
