<!-- src/modules/resources/views/ResourcesView.vue — P16 管理业务：资源监控真实页。
  数据全部取自 GET /api/v1/resources/monitoring 的真实值；GPU 不可用时明确显示
  “本机无 GPU（nvidia-smi 不可用）”，不编造数值。 -->
<script setup lang="ts">
import { onMounted } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import { AwButton, AwEmpty, AwPanel, AwStatusTag, toast } from '../../../shared/components'
import { useMonitoringStore, gpuLabel } from '../stores/monitoring'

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

onMounted(() => {
  refresh()
})
</script>

<template>
  <AdminPageContainer title="资源" subtitle="节点、GPU、引擎、队列与运行资源的监控（实时查询结果，非缓存快照）">
    <div class="p16-toolbar">
      <AwButton data-testid="monitoring-refresh" :loading="store.loading" @click="refresh">刷新</AwButton>
      <span v-if="store.updatedAt" class="p16-hint">上次刷新：{{ store.updatedAt }}</span>
      <span v-if="store.data" class="p16-live"><i />实时查询</span>
    </div>

    <AwEmpty v-if="!store.loading && !store.data" description="暂无监控数据" />
    <p v-if="store.error" class="p16-error" data-testid="monitoring-error">{{ store.error }}</p>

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
      </AwPanel>

      <AwPanel title="任务队列" data-testid="monitoring-queue">
        <dl>
          <div><dt>已提交任务</dt><dd>{{ store.data.queue.submittedTestTasks }}</dd></div>
          <div><dt>运行中任务</dt><dd>{{ store.data.queue.runningTestTasks }}</dd></div>
          <div><dt>测试任务总数</dt><dd>{{ store.data.queue.totalTestTasks }}</dd></div>
          <div><dt>旧版任务（legacy）</dt><dd>{{ store.data.queue.legacyTasks }}</dd></div>
        </dl>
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
        <p class="p16-hint">GPU 信息来自 nvidia-smi 实时查询；不可用时不显示任何编造数值。</p>
        <p class="p16-hint">GPU 摘要：{{ gpuLabel(store.data) }}</p>
      </AwPanel>
    </div>
  </AdminPageContainer>
</template>

<style scoped>
.p16-toolbar { display: flex; gap: 12px; align-items: center; margin-bottom: 10px; flex-wrap: wrap; }
.p16-error { color: var(--aw-color-danger); }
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
</style>
