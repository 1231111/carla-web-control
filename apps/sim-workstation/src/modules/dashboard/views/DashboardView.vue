<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import { AwButton, AwPanel, AwStatusTag } from '../../../shared/components'
import { ADMIN_NAV_ITEMS, NAV_GROUPS } from '../../../app/layout/nav'
import { api } from '../../../api'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import LiveConnectionBadge from '../../live-engine/components/LiveConnectionBadge.vue'

type CountKey = 'projects' | 'scenarios' | 'algorithms' | 'tasks'
type Count = { key: CountKey; title: string; path: string; value: number | null; error: string }
const counts = ref<Count[]>([
  { key: 'projects', title: '项目', path: '/projects', value: null, error: '' },
  { key: 'scenarios', title: '场景', path: '/scenarios', value: null, error: '' },
  { key: 'algorithms', title: '算法配置', path: '/algorithms', value: null, error: '' },
  { key: 'tasks', title: '测试任务', path: '/tasks', value: null, error: '' },
])
const live = useLiveEngineStore()
const engine = computed(() => live.status)
const engineError = ref('')
const loading = ref(false)
const updatedAt = ref('')
let generation = 0
const sourceText = computed(() => !engine.value ? '等待真实会话状态' : engine.value.connected ? '真实引擎会话' : '真实引擎未连接')
const sourceTone = computed(() => !engine.value ? 'default' : engine.value.connected ? 'success' : 'danger')
const workflow = [
  { step: '01', title: '配置场景与算法', detail: '固定场景版本、模型参数和输入输出契约。', path: '/scenarios' },
  { step: '02', title: '编排测试任务', detail: '绑定场景、算法和执行参数，检查执行条件。', path: '/tasks' },
  { step: '03', title: '执行与观察', detail: '显式开始运行，在工作站观察环境和传感器。', path: '/closed-loop' },
  { step: '04', title: '测评与导出', detail: '依据运行记录和规则出具结论，缺项不判通过。', path: '/evaluation' },
]
async function refresh(): Promise<void> {
  const token = ++generation
  loading.value = true
  const requests: Record<CountKey, () => Promise<unknown>> = {
    projects: () => api.listProjects(), scenarios: () => api.listScenarios(),
    algorithms: () => api.listAlgorithms(), tasks: () => api.listTestTasks(),
  }
  await Promise.all([
    ...counts.value.map(async card => {
      try {
        const result = await requests[card.key]() as Record<string, unknown>
        const list = result[card.key === 'tasks' ? 'testTasks' : card.key]
        if (!Array.isArray(list)) throw new Error('业务接口缺少记录列表')
        if (token === generation) { card.value = list.length; card.error = '' }
      } catch (error) {
        if (token === generation) { card.value = null; card.error = error instanceof Error ? error.message : String(error) }
      }
    }),
    (async () => {
      try {
        await live.refresh()
        if (token === generation) engineError.value = live.lastError
      } catch (error) {
        if (token === generation) engineError.value = error instanceof Error ? error.message : String(error)
      }
    })(),
  ])
  if (token === generation) { loading.value = false; updatedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false }) }
}
function openWorkstation(): void { window.open('/sim-workstation', '_blank', 'noopener') }
let releaseLive: (() => void) | null = null
onMounted(() => { releaseLive = live.acquire(); void refresh() })
onBeforeUnmount(() => { generation++; releaseLive?.() })
</script>

<template>
  <AdminPageContainer title="管理首页" subtitle="配置、执行、测评和数据管理各有独立页面；仿真工作站保持独立视口。">
    <template #header-actions>
      <AwButton :loading="loading" data-testid="dashboard-refresh" @click="refresh">刷新概览</AwButton>
      <AwButton variant="primary" data-testid="dashboard-open-workstation" @click="openWorkstation">进入仿真工作站</AwButton>
    </template>
    <div class="dashboard" data-testid="dashboard-view">
      <section class="overview-strip" aria-label="业务记录概览">
        <RouterLink v-for="card in counts" :key="card.key" :to="card.path" class="record-card" :data-testid="`overview-${card.key}`">
          <span>{{ card.title }}</span><strong>{{ card.value === null ? '—' : card.value }}</strong>
          <small :class="{ error: card.error }">{{ card.error ? '读取失败 · 点击查看' : loading ? '读取中' : '业务记录' }}</small>
          <span v-if="card.error" class="error-detail" role="status">{{ card.error }}</span>
        </RouterLink>
      </section>
      <AwPanel title="当前运行来源">
        <div class="source-row"><AwStatusTag :status="sourceTone" :label="sourceText" />
          <LiveConnectionBadge :status="engine" :sensor-feed="live.sensorFeed" :received-at-ms="live.statusReceivedAtMs" :channel-connected="live.wsState === 'open'" />
          <span v-if="engine">{{ engine.current_map || '—' }} · 车辆 {{ engine.ego?.id ?? '—' }} · {{ engine.autopilot_enabled ? '引擎自动驾驶开启' : '引擎自动驾驶未开启' }}</span>
          <RouterLink to="/sim-workstation">进入同一真实工作站 →</RouterLink>
        </div>
        <p v-if="engineError" class="error" role="status">{{ engineError }}</p>
        <p class="muted">{{ updatedAt ? `业务概览更新于 ${updatedAt}。` : '' }}真实会话通过共享长连接更新。打开页面只读取状态，管理记录不冒充当前真实运行结果。</p>
      </AwPanel>
      <section class="workflow" aria-label="测试业务流程">
        <RouterLink v-for="step in workflow" :key="step.step" :to="step.path" class="workflow-step">
          <span class="step-number">{{ step.step }}</span><h2>{{ step.title }}</h2><p>{{ step.detail }}</p>
        </RouterLink>
      </section>
      <div class="module-groups">
        <AwPanel v-for="group in NAV_GROUPS" :key="group.id" :title="group.title">
          <RouterLink v-for="entry in ADMIN_NAV_ITEMS.filter(i => i.group === group.id)" :key="entry.path" :to="entry.path" class="module-link" :title="entry.description">
            <span>{{ entry.title }}</span><span aria-hidden="true">↗</span>
          </RouterLink>
        </AwPanel>
      </div>
      <p class="scope-note">招标条款与实测证据在 <RouterLink to="/requirements">技术需求追踪</RouterLink> 中逐项核对。算法配置、演示运行和真实接入分别标识。</p>
    </div>
  </AdminPageContainer>
</template>

<style scoped>
.dashboard { display: flex; flex-direction: column; gap: 20px; }
.overview-strip, .workflow { display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: 16px; }
.record-card { position: relative; display: flex; flex-direction: column; gap: 9px; padding: 20px; background: var(--aw-color-panel); border: 1px solid var(--aw-color-border); border-radius: 8px; color: var(--aw-color-text-secondary); text-decoration: none; }
.record-card:hover, .workflow-step:hover { border-color: var(--aw-color-primary); }
.record-card strong { font-size: 32px; line-height: 1.2; color: var(--aw-color-text-primary); font-variant-numeric: tabular-nums; }
.record-card small, .muted, .scope-note { color: var(--aw-color-text-secondary); font-size: 12px; line-height: 1.7; }
.error, .record-card .error { color: var(--aw-color-danger); }
.error-detail { font-size: 11px; overflow-wrap: anywhere; }
.source-row { display: flex; align-items: center; flex-wrap: wrap; gap: 16px; font-size: 13px; }
.source-row a, .scope-note a { color: var(--aw-color-primary); text-decoration: none; }
.workflow-step { padding: 20px; border: 1px solid var(--aw-color-border); border-radius: 8px; text-decoration: none; color: var(--aw-color-text-primary); }
.step-number { color: var(--aw-color-primary); font-size: 12px; font-weight: 700; }
.workflow-step h2 { font-size: 15px; margin: 12px 0 8px; }.workflow-step p { font-size: 12px; line-height: 1.8; color: var(--aw-color-text-secondary); margin: 0; }
.module-groups { display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: 16px; }
.module-link { display: flex; justify-content: space-between; padding: 12px 0; border-bottom: 1px solid var(--aw-color-border); font-size: 13px; color: var(--aw-color-text-primary); text-decoration: none; }
.module-link:last-child { border: 0; }.module-link:hover { color: var(--aw-color-primary); }
@media(max-width: 1200px) { .module-groups, .workflow { grid-template-columns: repeat(2,minmax(0,1fr)); } }
@media(max-width: 760px) { .overview-strip { grid-template-columns: repeat(2,minmax(0,1fr)); }.module-groups, .workflow { grid-template-columns: 1fr; } }
</style>
