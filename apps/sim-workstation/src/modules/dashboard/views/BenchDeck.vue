<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { AwDialog } from '../../../shared/components'
import BenchIcon from '../../../app/layout/BenchIcon.vue'
import { getNavItem } from '../../../app/layout/nav'
import { useAppStore } from '../../../app/stores/app'
import { useCatalogue } from '../../../app/stores/catalogue'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { SENSOR_TITLES } from '../../live-engine/models/presentation/sensorCards'

const props = defineProps<{ vehicle: string; map: string; model: string }>()
const app = useAppStore()
const live = useLiveEngineStore()
const catalogue = useCatalogue()
const router = useRouter()
const visible = ref(false)
const selected = ref(0)
const cards = computed(() => {
  const ego = live.status?.connected && live.status.ego
  const sensors = live.telemetry?.sensors
  const channels = ego && sensors ? SENSOR_TITLES.filter(([key]) => sensors[key]?.parent_id === ego.id && sensors[key].sensor_id != null) : null
  return [
    { title: '车辆', icon: 'car', value: props.vehicle, detail: ego ? '自车 #' + ego.id : '车辆资源',
      message: '在车辆模型中管理车型和配置版本。编辑车辆资源不会替换当前自车。', to: 'vehicles' },
    { title: '场景', icon: 'scene', value: props.map, detail: '场景库 · 版本管理',
      message: '从场景库选择场景或编辑草稿。当前地图名称来自仿真引擎。', to: 'scenarios', list: catalogue.scenarios },
    { title: '算法模型', icon: 'cpu', value: props.model, detail: '模型版本 · 输入输出',
      message: '在算法模型中管理版本，并在测试任务中绑定。注册模型不代表已接入引擎。', to: 'algorithms', list: catalogue.algorithms },
    { title: '传感器', icon: 'activity', value: channels ? channels.length + ' 路遥测' : '传感器配置', detail: '参数 · 安装位置',
      message: channels?.length ? '遥测中匹配自车的通道有 ' + channels.map(c => c[2]).join('、') + '。数据时效见运行监控。' : '在传感器资源中管理配置，在运行监控中核对当前会话读数。', to: 'sensors' },
    { title: '环境', icon: 'weather', value: '天气与道路', detail: '环境资源 · 路况',
      message: '在道路与环境中配置天气和路况。当前会话未提供天气实测值。', to: 'environments' },
    { title: '动力学', icon: 'bolt', value: app.run?.dynamicsModel || '车辆物理档案', detail: app.run?.dynamicsModel ? '平台运行记录' : '参数 · 版本管理',
      message: '在车辆资源中查看和登记物理档案。保存档案不会向当前车辆下发参数。', to: 'vehicles' },
    { title: '评价目标', icon: 'shield', value: '测评规则', detail: '指标 · 阈值',
      message: '选择测评规则版本，核对公式、阈值和数据来源。', to: 'evaluation-rules' },
  ]
})
const current = computed(() => cards.value[selected.value])
</script>

<template>
  <section aria-label="仿真配置" class="deck" data-testid="bench-deck">
    <button v-for="(card, index) in cards" :key="card.title" type="button" aria-haspopup="dialog"
      :aria-label="'配置' + card.title" :title="card.value + ' · ' + card.detail" @click="selected = index; visible = true">
      <span><BenchIcon :name="card.icon" width="13" height="13" />{{ card.title }}<BenchIcon name="settings" width="12" height="12" /></span>
      <strong>{{ card.value }}</strong><small>{{ card.detail }}</small>
    </button>
    <AwDialog v-model="visible" :title="current.title + '配置'" width="min(460px, 90vw)"
      :confirm-text="'打开' + getNavItem(current.to).title" cancel-text="关闭" @confirm="router.push('/' + current.to)">
      <div class="details">
        <strong>{{ current.value }}</strong><p>{{ current.message }}</p>
        <template v-if="current.list">
          <p v-if="current.list.loading">读取中…</p>
          <p v-else-if="current.list.error" role="alert">{{ current.list.error }}</p>
          <p v-else-if="!current.list.items?.length">暂无记录</p>
          <nav v-else>
            <RouterLink v-for="row in current.list.items" :key="row.id" :to="{ path: '/' + current.to, query: { select: row.id } }">
              {{ row.name }} <small>{{ row.detail }}</small>
            </RouterLink>
          </nav>
        </template>
        <RouterLink v-if="current.to === 'scenarios'" to="/scenario-editor">打开场景编辑器 →</RouterLink>
        <RouterLink v-if="current.to === 'algorithms'" to="/tasks">配置测试任务 →</RouterLink>
        <RouterLink v-if="current.to === 'sensors'" to="/?panel=monitor" @click="visible = false">查看运行监控 →</RouterLink>
        <RouterLink v-if="current.to === 'evaluation-rules'" to="/metrics">管理指标定义 →</RouterLink>
      </div>
    </AwDialog>
  </section>
</template>

<style scoped>
.deck { display: grid; grid-template-columns: repeat(7, minmax(0,1fr)); gap: 8px; }
button { display: block; padding: 10px 12px; min-height: 85px; text-align: left; cursor: pointer; background: linear-gradient(#202324,#181b1c);
  border: 1px solid var(--bench-edge); border-radius: 9px; color: var(--aw-color-text-primary); }
button:hover { border-color: var(--aw-color-primary); background: #202c26; }
button span { display: flex; align-items: center; gap: 6px; font-size: 11px; letter-spacing: .04em; color: var(--bench-muted); }
button svg:first-child, .details a { color: var(--aw-color-primary); }
button svg:last-child { margin-left: auto; }
button strong, button small { display: block; white-space: nowrap; text-overflow: ellipsis; overflow: hidden; }
button strong { font-size: 13.5px; line-height: 1.5; margin: 6px 0 3px; }
small { font-size: 11px; color: var(--bench-muted); }
.details { overflow-wrap: anywhere; font-size: 13px; }
.details p { color: var(--aw-color-text-secondary); line-height: 1.7; }
.details nav { max-height: 30vh; overflow: auto; margin-bottom: 12px; }
.details nav a { display: flex; justify-content: space-between; padding: 9px 6px; gap: 10px; color: var(--aw-color-text-primary); border-top: 1px solid var(--bench-line); }
.details nav a:hover { background: #26322d; }
@container (max-width: 980px) { .deck { grid-template-columns: repeat(4, minmax(0,1fr)); } }
@container (max-width: 560px) { .deck { grid-template-columns: repeat(2, minmax(0,1fr)); } }
</style>
