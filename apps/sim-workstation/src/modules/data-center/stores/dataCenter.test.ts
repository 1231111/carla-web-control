/**
 * src/modules/data-center/stores/dataCenter.test.ts — P18 数据中心 store 测试：
 * 标签/文案、列表加载、归档/导出/清理的状态流转。判定与生成逻辑在后端
 * data_center.py，本文件只测前端 store 的展示与状态流转。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../api/index'
import {
  useDataCenterStore, bytesText, categoryLabel, completenessLabel,
  completenessStatus, exportStatus, exportStatusLabel, formatLabel,
} from './dataCenter'
import {
  fakeArchivePolicy, fakeArchiveRecord, fakeCatalogEntry,
  fakeCleanupResult, fakeDataCenterOverview, fakeExportJob, fakeLineage,
} from '../../../test-helpers'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({
  api: {
    getDataCenterOverview: vi.fn(),
    listCatalog: vi.fn(),
    getLineage: vi.fn(),
    listArchivePolicies: vi.fn(),
    createArchivePolicy: vi.fn(),
    deleteArchivePolicy: vi.fn(),
    listArchives: vi.fn(),
    archiveRun: vi.fn(),
    deleteArchive: vi.fn(),
    listExports: vi.fn(),
    createExport: vi.fn(),
    downloadExport: vi.fn(),
    deleteExport: vi.fn(),
    cleanupDataCenter: vi.fn(),
  },
  setApiActor: vi.fn(),
  getApiActor: vi.fn(() => null),
}))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

const mockedApi = vi.mocked(api)

function freshStore() {
  setActivePinia(createPinia())
  return useDataCenterStore()
}

beforeEach(() => { vi.clearAllMocks() })

describe('数据中心标签', () => {
  it('categoryLabel：九类中文名', () => {
    expect(categoryLabel('Scene')).toBe('场景')
    expect(categoryLabel('Trajectory')).toBe('轨迹')
    expect(categoryLabel('Report')).toBe('报告')
    expect(categoryLabel('Log')).toBe('日志')
  })

  it('completenessLabel / completenessStatus：缺失为 danger', () => {
    expect(completenessLabel('complete')).toBe('完整')
    expect(completenessLabel('partial')).toBe('部分')
    expect(completenessLabel('missing')).toBe('缺失')
    expect(completenessStatus('complete')).toBe('success')
    expect(completenessStatus('missing')).toBe('danger')
  })

  it('formatLabel：七种导出格式', () => {
    expect(formatLabel('json')).toBe('JSON')
    expect(formatLabel('trajectory')).toBe('轨迹（CSV）')
    expect(formatLabel('pdf')).toBe('测评报告（PDF）')
    expect(formatLabel('logs')).toBe('日志（JSON）')
  })

  it('exportStatus：就绪绿、失败红', () => {
    expect(exportStatusLabel('ready')).toBe('就绪')
    expect(exportStatusLabel('failed')).toBe('失败')
    expect(exportStatus('ready')).toBe('success')
    expect(exportStatus('failed')).toBe('danger')
  })

  it('bytesText：B/KB/MB', () => {
    expect(bytesText(null)).toBe('—')
    expect(bytesText(512)).toBe('512 B')
    expect(bytesText(2048)).toBe('2.0 KB')
    expect(bytesText(3 * 1024 * 1024)).toBe('3.00 MB')
  })
})

describe('数据中心 store', () => {
  it('loadOverview：九类计数进 store', async () => {
    mockedApi.getDataCenterOverview.mockResolvedValue(fakeDataCenterOverview())
    const store = freshStore()
    await store.loadOverview()
    expect(store.overview?.counts.Scene).toBe(3)
    expect(store.overview?.counts.Trajectory).toBe(1)
    expect(store.overview?.total).toBeGreaterThan(0)
    expect(store.error).toBeNull()
  })

  it('loadCatalog：列表加载与总量；失败保留旧列表', async () => {
    mockedApi.listCatalog.mockResolvedValueOnce({
      entries: [fakeCatalogEntry()], total: 1, limit: 50, offset: 0,
    })
    const store = freshStore()
    await store.loadCatalog({ category: 'Trajectory' })
    expect(store.entries).toHaveLength(1)
    expect(store.catalogTotal).toBe(1)
    mockedApi.listCatalog.mockRejectedValueOnce(new Error('后端不可达'))
    await expect(store.loadCatalog()).rejects.toThrow('后端不可达')
    expect(store.entries).toHaveLength(1)
    expect(store.error).toBe('后端不可达')
  })

  it('不同 Run 的请求倒序完成时仅接收最新查询，拒绝跨 Run 的错误响应', async () => {
    const store = freshStore()
    const result = (runId: string) => ({ entries: [fakeCatalogEntry({ runId })], total: 1, limit: 50, offset: 0 })
    let release!: (items: ReturnType<typeof result>) => void
    mockedApi.listCatalog.mockImplementationOnce(() => new Promise(resolve => { release = resolve }))
    const pending = store.loadCatalog({ runId: 'run-A' })
    mockedApi.listCatalog.mockResolvedValueOnce(result('run-B'))
    await store.loadCatalog({ runId: 'run-B' })
    release(result('run-A'))
    await pending
    expect(store.entries.map(entry => entry.runId)).toEqual(['run-B'])
    mockedApi.listCatalog.mockResolvedValueOnce(result('run-A'))
    await expect(store.loadCatalog({ runId: 'run-C' })).rejects.toThrow('其他 Run')
    expect(store.entries).toEqual([])
    expect(store.catalogTotal).toBe(0)
  })

  it('loadLineage：关联链进 store，缺失环节保留', async () => {
    mockedApi.getLineage.mockResolvedValue(fakeLineage())
    const store = freshStore()
    const chain = await store.loadLineage('run-1')
    expect(chain.missingCount).toBe(2)
    expect(store.lineage?.links.find((l) => l.key === 'task')?.status).toBe('missing')
  })

  it('archiveRun：新建清单置顶；重复归档抛错不改列表', async () => {
    mockedApi.archiveRun.mockResolvedValueOnce(fakeArchiveRecord())
    const store = freshStore()
    const rec = await store.archiveRun('run-1')
    expect(rec.runId).toBe('run-1')
    expect(store.archives).toHaveLength(1)
    mockedApi.archiveRun.mockRejectedValueOnce(new Error('run already archived: run-1'))
    await expect(store.archiveRun('run-1')).rejects.toThrow('already archived')
    expect(store.archives).toHaveLength(1)
  })

  it('createExport：新建作业置顶并选中；downloadExport 走下载', async () => {
    mockedApi.createExport.mockResolvedValueOnce(fakeExportJob())
    mockedApi.downloadExport.mockResolvedValueOnce(undefined)
    const store = freshStore()
    const job = await store.createExport({ runId: 'run-1' }, 'pdf')
    expect(job.format).toBe('pdf')
    expect(store.selectedExportId).toBe(job.id)
    await store.downloadExport(job)
    expect(mockedApi.downloadExport).toHaveBeenCalledWith(job)
  })

  it('previewCleanup / confirmCleanup：汇总进 store，确认后刷新列表', async () => {
    mockedApi.cleanupDataCenter.mockResolvedValueOnce(fakeCleanupResult({ dryRun: true }))
    mockedApi.listArchives.mockResolvedValueOnce({ archives: [], total: 0, limit: 50, offset: 0 })
    mockedApi.listExports.mockResolvedValueOnce({ exports: [], total: 0, limit: 50, offset: 0 })
    mockedApi.cleanupDataCenter.mockResolvedValueOnce(
      fakeCleanupResult({ dryRun: false, executed: true, deletedArchives: 1 }))
    const store = freshStore()
    const preview = await store.previewCleanup()
    expect(preview.dryRun).toBe(true)
    expect(preview.archives.count).toBe(1)
    const done = await store.confirmCleanup()
    expect(done.executed).toBe(true)
    expect(done.deletedArchives).toBe(1)
    expect(mockedApi.listArchives).toHaveBeenCalled()
    expect(mockedApi.listExports).toHaveBeenCalled()
  })

  it('createPolicy / deletePolicy：策略增删', async () => {
    mockedApi.createArchivePolicy.mockResolvedValueOnce(fakeArchivePolicy())
    mockedApi.deleteArchivePolicy.mockResolvedValueOnce({ deleted: 'pol-1' })
    const store = freshStore()
    const rec = await store.createPolicy({ retentionDays: 30 })
    expect(rec.retentionDays).toBe(30)
    expect(store.policies).toHaveLength(1)
    await store.deletePolicy('pol-1')
    expect(store.policies).toHaveLength(0)
  })
})
