<!-- src/modules/resources/views/ResourcesView.vue — P16 管理业务：资源监控真实页。
  数据全部取自 GET /api/v1/resources/monitoring 的真实值；GPU 不可用时明确显示
  “本机无 GPU（nvidia-smi 不可用）”，不编造数值。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import { AwButton, AwEmpty, AwPanel, AwStatusTag, toast } from '../../../shared/components'
import { useMonitoringStore } from '../stores/monitoring'

const store = useMonitoringStore()

async function refresh(): Promise<void> {
  try {
    await store.load()
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

function memLabel(total: number | null, available: number | null): string {
  if (total === null || total === undefined) return '未知'
  if (available === null || available === undefined) return `共 ${total} MB`
  return `共 ${total} MB · 可用 ${available} MB`
}

const autoRefresh = ref(false)
let timer: ReturnType<typeof setInterval> | undefined
watch(autoRefresh, (on) => {
  clearInterval(timer)
  if (on) timer = setInterval(() => { if (!store.loading) void refresh() }, 10000)
})
onBeforeUnmount(() => clearInterval(timer))

const updatedLabel = computed(() => {
  if (!store.updatedAt) return ''
  const t = new Date(store.updatedAt)
  return Number.isNaN(t.getTime()) ? store.updatedAt : t.toLocaleTimeString()
})

onMounted(() => {
  refresh()
})
</script>

<template>
  <AdminPageContainer title="资源" subtitle="节点、GPU、引擎、队列与运行资源的监控（实时查询结果，非缓存快照）">
    <div class="p16-toolbar">
      <AwButton variant="primary" data-testid="monitoring-refresh" :loading="store.loading" @click="refresh">刷新</AwButton>
      <label class="p16-auto"><input v-model="autoRefresh" type="checkbox" data-testid="monitoring-auto" />每 10 秒自动刷新</label>
      <span v-if="store.updatedAt" class="p16-hint">上次刷新：{{ updatedLabel }}</span>
      <RouterLink class="service-console-link" to="/services/management">服务运行台</RouterLink>
      <span v-if="store.data" class="p16-live"><i />实时查询</span>
    </div>

    <template v-if="!store.loading && !store.data">
        <AwEmpty description="暂无监控数据" />
        <div class="empty-next"><span class="p16-hint">下一步：确认平台后端已启动后重新查询；仍失败时看下方错误信息。</span>
        <AwButton variant="primary" data-testid="monitoring-retry" @click="refresh">重新查询</AwButton></div>
      </template>
    <p v-if="store.error" class="p16-error" data-testid="monitoring-error">{{ store.error }}
      <AwButton data-testid="monitoring-error-retry" :loading="store.loading" @click="refresh">重试</AwButton>
    </p>

    <div v-if="store.data" class="metric-grid">
      <AwPanel title="节点" data-testid="monitoring-node">
        <dl>
          <div><dt>CPU 核心数</dt><dd>{{ store.data.node.cpuCount ?? '未知' }}</dd></div>
          <div><dt>内存</dt><dd>{{ memLabel(store.data.node.memTotalMB, store.data.node.memAvailableMB) }}</dd></div>
        </dl>
      </AwPanel>

      <AwPanel title="引擎" data-testid="monitoring-engine">
        <dl>
          <div><dt>适配器</dt><dd>{{ store.data.engine.adapter }}</dd></div>
          <div><dt>状态</dt><dd>{{ store.data.engine.status }} ·
            <AwStatusTag :status="store.data.engine.connected ? 'success' : 'warning'" :label="store.data.engine.connected ? '已连接' : '未连接'" /></dd></div>
          <div><dt>当前 Run</dt><dd>{{ store.data.engine.runState ?? '无' }}</dd></div>
        </dl>
        <p v-if="!store.data.engine.connected" class="p16-hint" data-testid="monitoring-engine-next">
          引擎未连接，当前数值不代表仿真在运行。下一步：在工作站启动/连接引擎后再刷新本页。
        </p>
        <p><RouterLink to="/">打开仿真工作站 →</RouterLink></p>
      </AwPanel>

      <AwPanel title="任务队列" data-testid="monitoring-queue">
        <dl>
          <div><dt>已提交任务</dt><dd>{{ store.data.queue.submittedTestTasks }}</dd></div>
          <div><dt>运行中任务</dt><dd>{{ store.data.queue.runningTestTasks }}</dd></div>
          <div><dt>测试任务总数</dt><dd>{{ store.data.queue.totalTestTasks }}</dd></div>
          <div><dt>旧版任务（legacy）</dt><dd>{{ store.data.queue.legacyTasks }}</dd></div>
        </dl>
        <p v-if="store.data.queue.runningTestTasks > 0" class="p16-hint">有任务运行中，可在任务页看进度与绑定 Run。</p>
        <p><RouterLink to="/tasks">查看测试任务 →</RouterLink></p>
      </AwPanel>

      <AwPanel title="GPU" data-testid="monitoring-gpu">
        <p v-if="store.data.gpu.available" class="gpu-line">
          {{ store.data.gpu.name ?? 'GPU' }} ·
          显存 {{ store.data.gpu.memoryUsedMB ?? '—' }}/{{ store.data.gpu.memoryTotalMB ?? '—' }} MB ·
          利用率 {{ store.data.gpu.utilizationPct ?? '—' }}%
        </p>
        <p v-else data-testid="monitoring-gpu-unavailable" class="gpu-line">
          本机无 GPU（nvidia-smi 不可用）
          <span v-if="store.data.gpu.reason && store.data.gpu.reason !== '本机无 GPU（nvidia-smi 不可用）'">
            （{{ store.data.gpu.reason }}）
          </span>
        </p>
        <p v-if="!store.data.gpu.available" class="p16-hint" data-testid="monitoring-gpu-next">
          下一步：如需真实 CARLA 渲染与传感器数据，请在带 NVIDIA GPU 的机器上运行并确认 nvidia-smi 可用；本页不编造 GPU 数值。
        </p>
      </AwPanel>
    </div>
  </AdminPageContainer>
</template>

<style scoped>
.p16-toolbar { display: flex; gap: 12px; align-items: center; margin-bottom: 10px; flex-wrap: wrap; }
.p16-error { color: var(--aw-color-danger); }
.p16-auto { display: flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--bench-muted); }
.p16-auto input { accent-color: var(--aw-color-primary); }
a { color: var(--aw-color-info); }
.service-console-link { padding: 6px 11px; border-radius: 9px; background: var(--bench-accent-dim);
  color: var(--aw-color-text-primary); font-size: 12.5px; font-weight: 650; }
.p16-hint { color: var(--bench-muted); font-size: 11.5px; font-variant-numeric: tabular-nums; }
.p16-live { margin-left: auto; display: flex; align-items: center; gap: 7px; font: 11px var(--bench-mono);
  letter-spacing: .08em; color: var(--bench-muted); }
.p16-live i { width: 7px; height: 7px; border-radius: 50%; background: var(--aw-color-success);
  box-shadow: 0 0 0 3px rgb(53 208 127 / 18%); }
.metric-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; align-items: start; }
.metric-grid :deep(.aw-panel + .aw-panel) { margin-top: 0; }
dl { display: grid; gap: 0; margin: 0; }
dl div { display: flex; justify-content: space-between; align-items: baseline; gap: 16px;
  padding: 7px 0; border-bottom: 1px solid var(--bench-line); font-size: 12.5px; }
dl div:last-child { border-bottom: 0; padding-bottom: 2px; }
dl div:first-child { padding-top: 2px; }
dt { color: var(--bench-muted); flex: none; }
dd { margin: 0; text-align: right; font-family: var(--bench-mono); font-size: 12.5px;
  font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.gpu-line { margin: 2px 0 8px; font-size: 13px; line-height: 1.65; font-variant-numeric: tabular-nums; }
.metric-grid p { margin: 4px 0; line-height: 1.6; }
@media (max-width: 980px) { .metric-grid { grid-template-columns: minmax(0, 1fr); } }
.empty-next { display: flex; gap: var(--aw-space-md); align-items: center; justify-content: center; flex-wrap: wrap; padding-bottom: var(--aw-space-md); }
</style>
