<!-- src/modules/data-center/views/DataCenterView.vue — P18 数据中心：九类数据
  编目与索引、关联链、归档/保留/清理、按范围导出。只展示后端算出的真实值；
  缺失环节标“缺失”，导出缺失项列在作业记录里，绝不补造数据。 -->
<script setup lang="ts">
import { computed, inject, onMounted, ref, watch } from 'vue'
import { routeLocationKey } from 'vue-router'
import {
  AwButton, AwDialog, AwEmpty, AwInput, AwPanel, AwSelect, AwStatusTag, AwTable,
  confirmDialog, toast,
} from '../../../shared/components'
import {
  useDataCenterStore, bytesText, categoryLabel, completenessLabel,
  completenessStatus, exportStatus, exportStatusLabel, formatLabel,
  CATALOG_CATEGORIES,
} from '../stores/dataCenter'
import type { TableColumnItem } from '../../../shared/components'
import type { ExportFormat, ExportScope } from '../../../api'

const store = useDataCenterStore()
const route = inject(routeLocationKey, null)
const linkedRun = computed(() => {
  const id = route?.query.runId
  return route?.path === '/data-center' && typeof id === 'string' ? id.trim() : ''
})

const catalogCategory = ref('')
const catalogRunId = ref(linkedRun.value)
const catalogFrom = ref('')
const catalogTo = ref('')
const catalogOffset = ref(0)
const CATALOG_LIMIT = 50

const lineageRunId = ref(linkedRun.value)

const exportRunId = ref('')
const exportTaskId = ref('')
const exportFrom = ref('')
const exportTo = ref('')
const exportFormat = ref<ExportFormat>('json')

const policyRetention = ref('90')
const archiveRunId = ref('')

const policyDialogOpen = ref(false)
const policySaving = ref(false)

watch(linkedRun, runId => {
  if (route?.path !== '/data-center') return
  catalogRunId.value = lineageRunId.value = runId
  catalogCategory.value = catalogFrom.value = catalogTo.value = ''
  void doCatalogQuery()
})

onMounted(async () => {
  try {
    await Promise.all([
      store.loadOverview(), store.loadCatalog(linkedRun.value ? { runId: linkedRun.value } : {}), store.loadPolicies(),
      store.loadArchives(), store.loadExports(),
    ])
  } catch {
    // 加载失败时 store.error 已记，页面保留旧列表（P16 同款语义）。
  }
})

// ---- 数据总览 ----
const overviewRows = computed(() => {
  const counts: Record<string, number> = store.overview?.counts ?? {}
  return CATALOG_CATEGORIES.map((c) => ({
    id: c, category: categoryLabel(c), count: counts[c] ?? 0,
  }))
})

// ---- 编目查询 ----
const catalogColumns: TableColumnItem[] = [
  { prop: 'category', label: '类别', width: 90 },
  { prop: 'source', label: '来源' },
  { prop: 'runId', label: 'Run', width: 150 },
  { prop: 'count', label: '条数', width: 80 },
  { prop: 'size', label: '大小', width: 100 },
  { prop: 'completeness', label: '完整性', width: 90 },
  { prop: 'createdAt', label: '创建时间', width: 180 },
]
const catalogRows = computed(() =>
  store.entries.map((e) => ({
    id: e.id,
    category: categoryLabel(e.category),
    source: e.source,
    runId: e.runId ?? '—',
    count: e.count ?? '—',
    size: bytesText(e.size),
    completeness: completenessLabel(e.completeness),
    createdAt: e.createdAt ?? '—',
  })),
)
const categoryOptions = [
  { label: '全部类别', value: '' },
  ...CATALOG_CATEGORIES.map((c) => ({ label: categoryLabel(c), value: c })),
]

async function doCatalogQuery(): Promise<void> {
  catalogOffset.value = 0
  await queryCatalog()
}

async function queryCatalog(): Promise<void> {
  try {
    await store.loadCatalog({
      category: catalogCategory.value || undefined,
      runId: catalogRunId.value.trim() || undefined,
      from: catalogFrom.value.trim() || undefined,
      to: catalogTo.value.trim() || undefined,
      limit: CATALOG_LIMIT,
      offset: catalogOffset.value,
    })
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

async function catalogPrev(): Promise<void> {
  if (catalogOffset.value <= 0) return
  catalogOffset.value = Math.max(0, catalogOffset.value - CATALOG_LIMIT)
  await queryCatalog()
}

async function catalogNext(): Promise<void> {
  if (catalogOffset.value + CATALOG_LIMIT >= store.catalogTotal) return
  catalogOffset.value += CATALOG_LIMIT
  await queryCatalog()
}

// ---- 关联链 ----
async function doLineage(): Promise<void> {
  const runId = lineageRunId.value.trim()
  if (!runId) { toast.error('Run ID：不能为空'); return }
  try {
    await store.loadLineage(runId)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

// ---- 导出向导 ----
const formatOptions: { label: string; value: ExportFormat }[] = [
  { label: 'JSON（数据包）', value: 'json' },
  { label: 'CSV（编目）', value: 'csv' },
  { label: '场景（JSON）', value: 'scenario' },
  { label: '轨迹（CSV）', value: 'trajectory' },
  { label: '指标（CSV）', value: 'metrics' },
  { label: '日志（JSON）', value: 'logs' },
  { label: '测评报告（PDF）', value: 'pdf' },
]
const exportColumns: TableColumnItem[] = [
  { prop: 'format', label: '格式', width: 120 },
  { prop: 'status', label: '状态', width: 80 },
  { prop: 'recordCount', label: '记录数', width: 80 },
  { prop: 'fileSize', label: '大小', width: 100 },
  { prop: 'createdAt', label: '创建时间', width: 180 },
]
const exportRows = computed(() =>
  store.exports.map((j) => ({
    id: j.id,
    format: formatLabel(j.format),
    status: exportStatusLabel(j.status),
    recordCount: j.recordCount,
    fileSize: bytesText(j.fileSize),
    createdAt: j.createdAt,
  })),
)

function exportScope(): ExportScope {
  const scope: ExportScope = {}
  if (exportRunId.value.trim()) scope.runId = exportRunId.value.trim()
  else if (exportTaskId.value.trim()) scope.taskId = exportTaskId.value.trim()
  else {
    if (exportFrom.value.trim()) scope.from = exportFrom.value.trim()
    if (exportTo.value.trim()) scope.to = exportTo.value.trim()
  }
  return scope
}

async function doCreateExport(): Promise<void> {
  try {
    const job = await store.createExport(exportScope(), exportFormat.value)
    if (job.missing.length > 0) {
      toast.error(`导出完成，但有缺失项：${job.missing.join('；')}`)
    } else {
      toast.success(`导出完成：${job.recordCount} 条记录`)
    }
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

async function doDownloadExport(): Promise<void> {
  const job = store.selectedExport
  if (!job) return
  if (job.status !== 'ready') { toast.error(job.reason ?? '导出未就绪'); return }
  try {
    await store.downloadExport(job)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

// ---- 归档管理 ----
const policyColumns: TableColumnItem[] = [
  { prop: 'scope', label: '范围', width: 160 },
  { prop: 'retentionDays', label: '保留天数', width: 100 },
  { prop: 'enabled', label: '启用', width: 80 },
  { prop: 'createdAt', label: '创建时间', width: 180 },
]
const policyRows = computed(() =>
  store.policies.map((p) => ({
    id: p.id,
    scope: p.scope.type === 'all' ? '全部' : `项目 ${p.scope.projectId ?? ''}`,
    retentionDays: p.retentionDays,
    enabled: p.enabled ? '是' : '否',
    createdAt: p.createdAt,
  })),
)
const archiveColumns: TableColumnItem[] = [
  { prop: 'runId', label: 'Run', width: 200 },
  { prop: 'retainUntil', label: '保留至', width: 180 },
  { prop: 'items', label: '归档项', width: 100 },
  { prop: 'status', label: '状态', width: 90 },
  { prop: 'archivedAt', label: '归档时间', width: 180 },
]
const archiveRows = computed(() =>
  store.archives.map((a) => ({
    id: a.id,
    runId: a.runId,
    retainUntil: a.retainUntil,
    items: `${a.items.length} 项`,
    status: a.status,
    archivedAt: a.archivedAt,
  })),
)

async function savePolicy(): Promise<void> {
  const days = Number(policyRetention.value)
  if (!Number.isInteger(days) || days < 1 || days > 3650) {
    toast.error('保留天数须为 1–3650 的整数')
    return
  }
  policySaving.value = true
  try {
    await store.createPolicy({ scope: { type: 'all' }, retentionDays: days })
    policyDialogOpen.value = false
    toast.success('归档策略已创建')
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    policySaving.value = false
  }
}

async function doArchiveRun(): Promise<void> {
  const runId = archiveRunId.value.trim()
  if (!runId) { toast.error('Run ID：不能为空'); return }
  const ok = await confirmDialog({
    title: '归档确认',
    message: `归档终态 Run ${runId}（生成归档清单，不复制帧数据）？`,
  })
  if (!ok) return
  try {
    await store.archiveRun(runId)
    toast.success('归档完成')
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

async function doDeleteArchive(): Promise<void> {
  const rec = store.selectedArchive
  if (!rec) return
  const ok = await confirmDialog({
    title: '删除归档确认',
    message: `删除 Run ${rec.runId} 的归档清单？只删清单，不动原始场景/回放/测评记录。`,
  })
  if (!ok) return
  try {
    await store.deleteArchive(rec.id)
    toast.success('归档清单已删除')
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

// ---- 清理 ----
async function doPreviewCleanup(): Promise<void> {
  try {
    await store.previewCleanup()
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

async function doConfirmCleanup(): Promise<void> {
  const preview = store.cleanupPreview
  if (!preview || preview.totalCount === 0) { toast.error('无可清理项'); return }
  const ok = await confirmDialog({
    title: '清理确认',
    message: `将删除 ${preview.archives.count} 条过期归档清单与 ${preview.exportJobs.count} 个过期/失败导出作业（共 ${preview.totalCount} 项，约 ${bytesText(preview.totalBytes)}）。原始场景/回放/测评记录不受影响。确定执行？`,
  })
  if (!ok) return
  try {
    const res = await store.confirmCleanup()
    toast.success(`清理完成：删除 ${res.deletedArchives ?? 0} 条归档、${res.deletedExportJobs ?? 0} 个导出作业`)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
</script>

<template>
  <div class="p18-page" data-testid="data-center-page">
    <AwPanel title="数据总览（全平台）" data-testid="data-center-overview">
      <p v-if="store.overview">
        共 {{ store.overview.total }} 条编目记录
        <span class="p18-hint">（总大小约 {{ bytesText(store.overview.totalSize) }}；实时 Run：{{ store.overview.liveRun ? `${store.overview.liveRun.runId}（${store.overview.liveRun.state}）` : '无' }}）</span>
      </p>
      <div class="p18-metrics">
        <div v-for="row in overviewRows" :key="row.id" class="p18-metric">
          <span class="p18-metric-label">{{ row.category }}</span>
          <strong class="p18-metric-value">{{ row.count }}</strong>
        </div>
      </div>
      <p v-if="!store.overview" class="p18-hint">暂无数据（后端未连接或尚无编目记录）</p>
    </AwPanel>

    <AwPanel title="编目查询" data-testid="data-center-catalog">
      <div class="p18-toolbar">
        <AwSelect v-model="catalogCategory" :options="categoryOptions" data-testid="data-center-category" />
        <AwInput v-model="catalogRunId" placeholder="按 Run ID 过滤（可选）" data-testid="data-center-run-filter" />
        <AwInput v-model="catalogFrom" placeholder="开始时间（ISO，可选）" data-testid="data-center-from" />
        <AwInput v-model="catalogTo" placeholder="结束时间（ISO，可选）" data-testid="data-center-to" />
        <AwButton variant="primary" data-testid="data-center-query" @click="doCatalogQuery">查询</AwButton>
      </div>
      <AwTable size="small"
        :columns="catalogColumns"
        :data="catalogRows"
        :loading="store.loading"
        row-key="id"
        empty-text="该范围无记录"
        @row-click="(row) => store.selectEntry(String(row.id))"
      />
      <p class="p18-hint">共 {{ store.catalogTotal }} 条（每页 {{ CATALOG_LIMIT }} 条）</p>
      <div class="p18-toolbar">
        <AwButton :disabled="catalogOffset <= 0" data-testid="data-center-prev" @click="catalogPrev">上一页</AwButton>
        <AwButton :disabled="catalogOffset + CATALOG_LIMIT >= store.catalogTotal" data-testid="data-center-next" @click="catalogNext">下一页</AwButton>
      </div>
      <div v-if="store.selectedEntry">
        <h4>条目详情</h4>
        <p>来源：{{ store.selectedEntry.source }} · 完整性：
          <AwStatusTag :status="completenessStatus(store.selectedEntry.completeness)" :label="completenessLabel(store.selectedEntry.completeness)" />
        </p>
      </div>
    </AwPanel>

    <AwPanel title="关联链" data-testid="data-center-lineage">
      <div class="p18-toolbar">
        <AwInput v-model="lineageRunId" placeholder="输入 Run ID" data-testid="data-center-lineage-run" />
        <AwButton variant="primary" data-testid="data-center-lineage-query" @click="doLineage">查询关联链</AwButton>
      </div>
      <div v-if="store.lineage">
        <p>Run {{ store.lineage.runId }} · 缺失 {{ store.lineage.missingCount }} 环节</p>
        <AwTable size="small"
          :columns="[{ prop: 'label', label: '环节', width: 120 }, { prop: 'status', label: '状态', width: 90 }, { prop: 'detail', label: '说明' }]"
          :data="store.lineage.links.map((l) => ({ id: l.key, label: l.label, status: l.status === 'present' ? '存在' : '缺失', detail: l.detail }))"
          row-key="id"
        />
        <p class="p18-hint">缺失环节明确标“缺失”，不编造。</p>
      </div>
      <AwEmpty v-else description="输入 Run ID 查询其完整关联链" />
    </AwPanel>

    <AwPanel title="导出向导" data-testid="data-center-export">
      <p class="p18-hint">选范围 → 选格式 → 创建导出 → 下载。导出前请确认下方作业的缺失项；缺失数据不补造。</p>
      <div class="p18-toolbar">
        <AwInput v-model="exportRunId" placeholder="Run ID（可选）" data-testid="data-center-export-run" />
        <AwInput v-model="exportTaskId" placeholder="任务 ID（可选）" data-testid="data-center-export-task" />
        <AwInput v-model="exportFrom" placeholder="开始时间（ISO，可选）" data-testid="data-center-export-from" />
        <AwInput v-model="exportTo" placeholder="结束时间（ISO，可选）" data-testid="data-center-export-to" />
        <AwSelect v-model="exportFormat" :options="formatOptions" data-testid="data-center-export-format" />
        <AwButton variant="primary" data-testid="data-center-export-create" @click="doCreateExport">创建导出</AwButton>
      </div>
      <AwTable size="small"
        :columns="exportColumns"
        :data="exportRows"
        :loading="store.loading"
        row-key="id"
        empty-text="暂无导出作业"
        @row-click="(row) => store.selectExport(String(row.id))"
      />
      <div v-if="store.selectedExport">
        <p>作业 {{ store.selectedExport.id }}：
          <AwStatusTag :status="exportStatus(store.selectedExport.status)" :label="exportStatusLabel(store.selectedExport.status)" />
          <span v-if="store.selectedExport.missing.length > 0" class="p18-warn">缺失项：{{ store.selectedExport.missing.join('；') }}</span>
          <span v-else class="p18-hint">无缺失项</span>
        </p>
        <p v-if="store.selectedExport.reason" class="p18-warn">失败原因：{{ store.selectedExport.reason }}</p>
        <div class="p18-toolbar">
          <AwButton variant="primary" :disabled="store.selectedExport.status !== 'ready'" data-testid="data-center-export-download" @click="doDownloadExport">下载</AwButton>
        </div>
      </div>
    </AwPanel>

    <AwPanel title="归档策略" data-testid="data-center-policies">
      <div class="p18-toolbar">
        <AwButton variant="primary" data-testid="data-center-policy-new" @click="policyDialogOpen = true">新建策略</AwButton>
      </div>
      <AwTable size="small"
        :columns="policyColumns"
        :data="policyRows"
        :loading="store.loading"
        row-key="id"
        empty-text="暂无归档策略"
      />
    </AwPanel>

    <AwPanel title="归档清单" data-testid="data-center-archives">
      <div class="p18-toolbar">
        <AwInput v-model="archiveRunId" placeholder="输入终态 Run ID" data-testid="data-center-archive-run" />
        <AwButton variant="primary" data-testid="data-center-archive-create" @click="doArchiveRun">归档</AwButton>
        <AwButton :disabled="!store.selectedArchive" data-testid="data-center-archive-delete" @click="doDeleteArchive">删除选中清单</AwButton>
      </div>
      <AwTable size="small"
        :columns="archiveColumns"
        :data="archiveRows"
        :loading="store.loading"
        row-key="id"
        empty-text="暂无归档"
        @row-click="(row) => store.selectArchive(String(row.id))"
      />
      <p class="p18-hint">归档清单只存数据指针与校验和，不复制帧数据；删除清单不动原始记录。</p>
    </AwPanel>

    <AwPanel title="清理" data-testid="data-center-cleanup">
      <p class="p18-hint">只删过期归档清单与过期/失败导出作业，永不删原始场景/回放/测评记录；有运行中 Run 时不可执行清理。</p>
      <div class="p18-toolbar">
        <AwButton data-testid="data-center-cleanup-preview" @click="doPreviewCleanup">查看清理影响</AwButton>
        <AwButton variant="primary" :disabled="!store.cleanupPreview || store.cleanupPreview.totalCount === 0" data-testid="data-center-cleanup-confirm" @click="doConfirmCleanup">确认执行清理</AwButton>
      </div>
      <p v-if="store.cleanupPreview">
        将删除 {{ store.cleanupPreview.archives.count }} 条过期归档清单（{{ bytesText(store.cleanupPreview.archives.bytes) }}）与
        {{ store.cleanupPreview.exportJobs.count }} 个过期/失败导出作业（{{ bytesText(store.cleanupPreview.exportJobs.bytes) }}），
        共 {{ store.cleanupPreview.totalCount }} 项。
      </p>
    </AwPanel>

    <AwDialog
      v-model="policyDialogOpen"
      title="新建归档策略"
      :confirm-loading="policySaving"
      @confirm="savePolicy"
    >
      <div class="p18-form">
        <label>保留天数（1–3650，默认 90）</label>
        <AwInput v-model="policyRetention" placeholder="90" />
        <p class="p18-hint">策略范围为全部终态 Run；清理只删超出保留期的归档清单。</p>
      </div>
    </AwDialog>
  </div>
</template>

<style scoped>
.p18-page { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.p18-page :deep(.aw-panel-body) { padding: 10px 14px; }
.p18-page p { margin: 4px 0 8px; }
.p18-metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(118px, 1fr)); gap: 8px; }
.p18-metric { display: flex; align-items: baseline; justify-content: space-between; gap: 8px;
  padding: 8px 12px; border-radius: 4px; background: var(--aw-color-panel-secondary); min-width: 0; }
.p18-metric-label { color: var(--aw-color-text-secondary); font-size: 12px; white-space: nowrap; }
.p18-metric-value { font-size: 18px; font-variant-numeric: tabular-nums; }
.p18-toolbar { display: flex; gap: 10px; margin-bottom: 10px; align-items: center; flex-wrap: wrap; }
.p18-toolbar :deep(.aw-select) { width: 180px; flex: 0 0 auto; }
.p18-toolbar :deep(.aw-input) { width: 230px; flex: 0 1 auto; }
.p18-hint { color: var(--aw-color-text-secondary); font-size: 12px; }
.p18-warn { color: var(--aw-color-warning); }
.p18-form { display: flex; flex-direction: column; gap: var(--aw-space-sm); }
.p18-form label { font-size: 12px; color: var(--aw-color-text-secondary); }
</style>
