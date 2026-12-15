<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../../../api'
import { capabilityLabels, type CapabilityRegistry, type ExecutionMode } from '../../requirements/models/capabilityRegistry'
import { testModes } from '../models/benchTask'
import BenchTaskComposer from './BenchTaskComposer.vue'
import BenchIcon from '../../../app/layout/BenchIcon.vue'
import { useAppStore } from '../../../app/stores/app'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { SENSOR_TITLES } from '../../live-engine/models/presentation/sensorCards'

const props = defineProps<{ vehicle: string; map: string; model: string }>()
const app = useAppStore()
const live = useLiveEngineStore()
const mode = ref<ExecutionMode>('single-ai')
const registry = shallowRef<CapabilityRegistry>()
const availability = computed(() => registry.value?.modes.find(row => row.id === mode.value))
const composer = ref<InstanceType<typeof BenchTaskComposer>>()
const route = useRoute()
watch([() => route.query.taskId, registry], ([id, value]) => {
  if (typeof id !== 'string' || !id || !value || !composer.value || composer.value.locked) return
  composer.value.restoreTask(id, value.sha256)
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
  return [
    { title: '车辆', icon: 'car', value: props.vehicle, detail: ego ? '自车 #' + ego.id : '车辆资源',
      message: '在车辆模型中管理车型和配置版本。编辑车辆资源不会替换当前自车。', to: 'vehicles' },
    { title: '场景', icon: 'scene', value: props.map, detail: '场景库 · 版本管理',
      message: '从场景库选择场景或编辑草稿。当前地图名称来自仿真引擎。', to: 'scenarios' },
    { title: '算法模型', icon: 'cpu', value: props.model, detail: '模型版本 · 输入输出',
      message: '在算法模型中管理版本，并在测试任务中绑定。注册模型不代表已接入引擎。', to: 'algorithms' },
    { title: '传感器', icon: 'activity', value: channels ? channels.length + ' 路遥测' : '传感器配置', detail: '参数 · 安装位置',
      message: channels?.length ? '遥测中匹配自车的通道有 ' + channels.map(c => c[2]).join('、') + '。数据时效见运行监控。' : '在传感器资源中管理配置，在运行监控中核对当前会话读数。', to: 'sensors' },
    { title: '环境', icon: 'weather', value: '天气与道路', detail: '环境资源 · 路况',
      message: '在道路与环境中配置天气和路况。当前会话未提供天气实测值。', to: 'environments' },
    { title: '动力学', icon: 'bolt', value: app.run?.dynamicsModel || '车辆物理档案', detail: app.run?.dynamicsModel ? '平台运行记录' : '参数 · 版本管理',
      message: '在车辆资源中查看和登记物理档案。保存档案不会向当前车辆下发参数。', to: 'vehicles' },
    { title: '评价目标', icon: 'shield', value: '测评规则', detail: '指标 · 阈值',
      message: '选择测评规则版本，核对公式、阈值和数据来源。', to: 'evaluation-rules' },
    ...(mode.value === 'multi-vut' ? [{
      title: '云控', icon: 'data', value: '自建云控', detail: 'VUT · BSM · 协同调度',
      message: '须绑定自建云控服务和调度策略版本，并核验至少四辆 VUT 的逐车执行回执。', to: 'cloud-control',
    }] : []),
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
      <button type="button" aria-haspopup="dialog" @click="composer?.open()">{{ composer?.summary || '配置测试任务' }}</button>
    </div>
    <button v-for="(card, index) in cards" :key="card.title" type="button" aria-haspopup="dialog"
      :aria-label="'配置' + card.title" :title="card.value + ' · ' + card.detail" @click="composer?.open(index)">
      <span><BenchIcon :name="card.icon" width="13" height="13" />{{ card.title }}<BenchIcon name="settings" width="12" height="12" /></span>
      <strong>{{ card.value }}</strong><small>{{ card.detail }}</small>
    </button>
    <BenchTaskComposer ref="composer" :mode="mode" :registry="registry" :cards="cards" />
  </section>
</template>

<style scoped>
.deck { display: grid; grid-template-columns: repeat(7, minmax(0,1fr)); gap: 8px; }
.deck.multi { grid-template-columns: repeat(8, minmax(0,1fr)); }
.mode { grid-column: 1 / -1; display: flex; align-items: center; gap: 8px; min-width: 0; color: var(--bench-muted); font-size: 12px; }
.mode span { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mode select, .mode button { padding: 5px 9px; border: 1px solid var(--bench-edge); border-radius: 5px; font-size: 12px;
  background: var(--aw-color-panel); color: var(--aw-color-text-primary); min-height: 29px; }
.mode button { color: var(--aw-color-primary); }
button { display: block; padding: 10px 12px; min-height: 85px; text-align: left; cursor: pointer; background: linear-gradient(#202324,#181b1c);
  border: 1px solid var(--bench-edge); border-radius: 9px; color: var(--aw-color-text-primary); }
button:hover { border-color: var(--aw-color-primary); background: #202c26; }
button span { display: flex; align-items: center; gap: 6px; font-size: 11px; letter-spacing: .04em; color: var(--bench-muted); }
button svg:first-child { color: var(--aw-color-primary); }
button svg:last-child { margin-left: auto; }
button strong, button small { display: block; white-space: nowrap; text-overflow: ellipsis; overflow: hidden; }
button strong { font-size: 13.5px; line-height: 1.5; margin: 6px 0 3px; }
small { font-size: 11px; color: var(--bench-muted); }
@container (max-width: 980px) { .deck, .deck.multi { grid-template-columns: repeat(4, minmax(0,1fr)); } }
@container (max-width: 560px) { .deck, .deck.multi { grid-template-columns: repeat(2, minmax(0,1fr)); } .mode { flex-wrap: wrap; } }
</style>
