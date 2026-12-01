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
    </div>

    <AwEmpty v-if="!store.loading && !store.data" description="暂无监控数据" />
    <p v-if="store.error" class="p16-error" data-testid="monitoring-error">{{ store.error }}</p>

    <template v-if="store.data">
      <AwPanel title="节点" data-testid="monitoring-node">
        <p>CPU 核心数：{{ store.data.node.cpuCount ?? '未知' }}</p>
        <p>内存：{{ memLabel(store.data.node.memTotalMB, store.data.node.memAvailableMB) }}</p>
      </AwPanel>

      <AwPanel title="引擎" data-testid="monitoring-engine">
        <p>适配器：{{ store.data.engine.adapter }}</p>
        <p>
          状态：{{ store.data.engine.status }} ·
          <AwStatusTag :status="store.data.engine.connected ? 'success' : 'warning'" :label="store.data.engine.connected ? '已连接' : '未连接'" />
        </p>
        <p>当前 Run：{{ store.data.engine.runState ?? '无' }}</p>
      </AwPanel>

      <AwPanel title="任务队列" data-testid="monitoring-queue">
        <p>已提交任务：{{ store.data.queue.submittedTestTasks }}</p>
        <p>运行中任务：{{ store.data.queue.runningTestTasks }}</p>
        <p>测试任务总数：{{ store.data.queue.totalTestTasks }}</p>
        <p>旧版任务（legacy）：{{ store.data.queue.legacyTasks }}</p>
      </AwPanel>

      <AwPanel title="GPU" data-testid="monitoring-gpu">
        <p v-if="store.data.gpu.available">
          {{ store.data.gpu.name ?? 'GPU' }} ·
          显存 {{ store.data.gpu.memoryUsedMB ?? '—' }}/{{ store.data.gpu.memoryTotalMB ?? '—' }} MB ·
          利用率 {{ store.data.gpu.utilizationPct ?? '—' }}%
        </p>
        <p v-else data-testid="monitoring-gpu-unavailable">
          本机无 GPU（nvidia-smi 不可用）
          <span v-if="store.data.gpu.reason && store.data.gpu.reason !== '本机无 GPU（nvidia-smi 不可用）'">
            （{{ store.data.gpu.reason }}）
          </span>
        </p>
        <p class="p16-hint">GPU 信息来自 nvidia-smi 实时查询；不可用时不显示任何编造数值。</p>
        <p class="p16-hint">GPU 摘要：{{ gpuLabel(store.data) }}</p>
      </AwPanel>
    </template>
  </AdminPageContainer>
</template>

<style scoped>
.p16-toolbar {
  display: flex;
  gap: var(--aw-space-md);
  align-items: center;
  margin-bottom: var(--aw-space-md);
}
.p16-error {
  color: var(--aw-color-danger);
}
.p16-hint {
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-sm);
}
</style>
