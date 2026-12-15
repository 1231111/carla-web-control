/**
 * src/modules/data-center/stores/dataCenter.ts — P18 数据中心：编目查询、
 * 关联链、归档策略/清单、导出作业、清理。展示层只呈现后端算出的真实值；
 * 缺失环节标“缺失”，绝不编造（关联链与导出均以 missing[] 为准）。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../../../api'
import type { StatusKind } from '../../../shared/components'
import type {
  ArchivePolicy, ArchiveRecord, CatalogQuery, CleanupResult,
  DataCatalogCategory, DataCatalogEntry, DataCenterOverview, ExportFormat,
  ExportJob, ExportScope, Lineage,
} from '../../../api'

export const CATALOG_CATEGORIES: DataCatalogCategory[] = [
  'Scene', 'Vehicle', 'Control', 'Trajectory', 'Sensor',
  'Event', 'Log', 'Metric', 'Report',
]

export function categoryLabel(category: string): string {
  const labels: Record<string, string> = {
    Scene: '场景', Vehicle: '车辆', Control: '控制', Trajectory: '轨迹',
    Sensor: '传感器', Event: '事件', Log: '日志', Metric: '指标', Report: '报告',
  }
  return labels[category] ?? category
}

export function completenessLabel(status: string): string {
  return status === 'complete' ? '完整' : status === 'partial' ? '部分' : '缺失'
}

export function completenessStatus(status: string): StatusKind {
  return status === 'complete' ? 'success' : status === 'partial' ? 'warning' : 'danger'
}

export function formatLabel(format: ExportFormat | string): string {
  const labels: Record<string, string> = {
    json: 'JSON', csv: 'CSV（编目）', scenario: '场景（JSON）',
    trajectory: '轨迹（CSV）', metrics: '指标（CSV）', logs: '日志（JSON）',
    pdf: '测评报告（PDF）',
  }
  return labels[format] ?? format
}

export function exportStatusLabel(status: string): string {
  return status === 'ready' ? '就绪' : status === 'failed' ? '失败' : status
}

export function exportStatus(status: string): StatusKind {
  return status === 'ready' ? 'success' : 'danger'
}

/** 字节数展示：B/KB/MB 两档。 */
export function bytesText(size: number | null | undefined): string {
  if (size === null || size === undefined) return '—'
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / (1024 * 1024)).toFixed(2)} MB`
}

export const useDataCenterStore = defineStore('dataCenter', () => {
  const overview = ref<DataCenterOverview | null>(null)
  const entries = ref<DataCatalogEntry[]>([])
  const catalogTotal = ref(0)
  const lineage = ref<Lineage | null>(null)
  const policies = ref<ArchivePolicy[]>([])
  const archives = ref<ArchiveRecord[]>([])
  const archivesTotal = ref(0)
  const exports = ref<ExportJob[]>([])
  const exportsTotal = ref(0)
  const cleanupPreview = ref<CleanupResult | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)
  const selectedEntryId = ref<string | null>(null)
  const selectedArchiveId = ref<string | null>(null)
  const selectedExportId = ref<string | null>(null)
  const actingExportId = ref<string | null>(null)

  const selectedEntry = computed(() =>
    entries.value.find((e) => e.id === selectedEntryId.value) ?? null)
  const selectedArchive = computed(() =>
    archives.value.find((a) => a.id === selectedArchiveId.value) ?? null)
  const selectedExport = computed(() =>
    exports.value.find((e) => e.id === selectedExportId.value) ?? null)

  function selectEntry(id: string | null): void { selectedEntryId.value = id }
  function selectArchive(id: string | null): void { selectedArchiveId.value = id }
  function selectExport(id: string | null): void { selectedExportId.value = id }

  function fail(e: unknown): never {
    error.value = e instanceof Error ? e.message : String(e)
    throw e
  }

  async function loadOverview(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      overview.value = await api.getDataCenterOverview()
    } catch (e) { fail(e) } finally { loading.value = false }
  }

  let catalogRequest = 0
  let catalogRun: string | undefined
  async function loadCatalog(query: CatalogQuery = {}): Promise<void> {
    const request = ++catalogRequest
    // A failed refresh may retain the last page for this Run only.
    if (catalogRun !== query.runId) {
      entries.value = []
      catalogTotal.value = 0
      selectedEntryId.value = null
      lineage.value = null
      catalogRun = query.runId
    }
    loading.value = true
    error.value = null
    try {
      const res = await api.listCatalog({ limit: 50, ...query })
      if (request !== catalogRequest) return
      if (query.runId && res.entries?.some(entry => entry.runId !== query.runId)) {
        throw new Error('数据编目返回了其他 Run 的记录，已阻止显示')
      }
      entries.value = res.entries ?? []
      catalogTotal.value = res.total
    } catch (e) {
      if (request === catalogRequest) fail(e)
    } finally {
      if (request === catalogRequest) loading.value = false
    }
  }

  async function loadLineage(runId: string): Promise<Lineage> {
    loading.value = true
    error.value = null
    try {
      lineage.value = await api.getLineage(runId)
      return lineage.value
    } catch (e) { fail(e) } finally { loading.value = false }
  }

  async function loadPolicies(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const res = await api.listArchivePolicies()
      policies.value = res.archivePolicies ?? []
    } catch (e) { fail(e) } finally { loading.value = false }
  }

  async function createPolicy(input: Parameters<typeof api.createArchivePolicy>[0]): Promise<ArchivePolicy> {
    loading.value = true
    error.value = null
    try {
      const rec = await api.createArchivePolicy(input)
      policies.value = [...policies.value, rec]
      return rec
    } catch (e) { fail(e) } finally { loading.value = false }
  }

  async function deletePolicy(id: string): Promise<void> {
    loading.value = true
    error.value = null
    try {
      await api.deleteArchivePolicy(id)
      policies.value = policies.value.filter((p) => p.id !== id)
    } catch (e) { fail(e) } finally { loading.value = false }
  }

  async function loadArchives(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const res = await api.listArchives()
      archives.value = res.archives ?? []
      archivesTotal.value = res.total
    } catch (e) { fail(e) } finally { loading.value = false }
  }

  async function archiveRun(runId: string, policyId?: string): Promise<ArchiveRecord> {
    loading.value = true
    error.value = null
    try {
      const rec = await api.archiveRun(runId, policyId)
      archives.value = [rec, ...archives.value]
      archivesTotal.value += 1
      return rec
    } catch (e) { fail(e) } finally { loading.value = false }
  }

  async function deleteArchive(id: string): Promise<void> {
    loading.value = true
    error.value = null
    try {
      await api.deleteArchive(id)
      archives.value = archives.value.filter((a) => a.id !== id)
      archivesTotal.value = Math.max(0, archivesTotal.value - 1)
    } catch (e) { fail(e) } finally { loading.value = false }
  }

  async function loadExports(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const res = await api.listExports()
      exports.value = res.exports ?? []
      exportsTotal.value = res.total
    } catch (e) { fail(e) } finally { loading.value = false }
  }

  async function createExport(scope: ExportScope, format: ExportFormat): Promise<ExportJob> {
    loading.value = true
    error.value = null
    try {
      const job = await api.createExport({ scope, format })
      exports.value = [job, ...exports.value]
      exportsTotal.value += 1
      selectedExportId.value = job.id
      return job
    } catch (e) { fail(e) } finally { loading.value = false }
  }

  async function downloadExport(job: ExportJob): Promise<void> {
    actingExportId.value = job.id
    error.value = null
    try {
      await api.downloadExport(job)
    } catch (e) { fail(e) } finally { actingExportId.value = null }
  }

  async function deleteExport(id: string): Promise<void> {
    loading.value = true
    error.value = null
    try {
      await api.deleteExport(id)
      exports.value = exports.value.filter((e) => e.id !== id)
      exportsTotal.value = Math.max(0, exportsTotal.value - 1)
    } catch (e) { fail(e) } finally { loading.value = false }
  }

  /** 清理影响汇总（dryRun，不执行）。 */
  async function previewCleanup(): Promise<CleanupResult> {
    loading.value = true
    error.value = null
    try {
      cleanupPreview.value = await api.cleanupDataCenter({})
      return cleanupPreview.value
    } catch (e) { fail(e) } finally { loading.value = false }
  }

  /** 确认执行清理（仅 admin；有运行中 Run 时后端 409）。 */
  async function confirmCleanup(): Promise<CleanupResult> {
    loading.value = true
    error.value = null
    try {
      const res = await api.cleanupDataCenter({ confirm: true })
      cleanupPreview.value = res
      await loadArchives()
      await loadExports()
      return res
    } catch (e) { fail(e) } finally { loading.value = false }
  }

  return {
    overview, entries, catalogTotal, lineage, policies, archives,
    archivesTotal, exports, exportsTotal, cleanupPreview, loading, error,
    selectedEntryId, selectedArchiveId, selectedExportId, actingExportId,
    selectedEntry, selectedArchive, selectedExport,
    selectEntry, selectArchive, selectExport,
    loadOverview, loadCatalog, loadLineage, loadPolicies, createPolicy,
    deletePolicy, loadArchives, archiveRun, deleteArchive, loadExports,
    createExport, downloadExport, deleteExport, previewCleanup, confirmCleanup,
  }
})
