import { ref } from 'vue'
import { api, type EngineStatus } from '../../../api'
import { readBsm, readBsmExport, type BsmSample } from '../services/bsm'

export const BSM_ATTRIBUTION_NOTE = '适配器保留记录；Run归属未提供，未验证'

// The active Run is only an observation context. Stable reads do not prove
// row attribution: the backend BSM buffer can retain records across Runs.
export function bsmSourceKey(status: EngineStatus | null) {
  return status ? `${status.adapter}:${status.connected}:${status.runRecord?.id ?? ''}:${status.runRecord?.runId ?? ''}` : ''
}
export function coverageText(sample: BsmSample | null): string {
  if (!sample || sample.records.length === 0) return '尚无报文样本'
  const ids = new Set(sample.records.map(r => r.vehicleId).filter(id => typeof id === 'string' && id.length))
  return `缓冲样本含${ids.size}个不同车辆ID；Run归属与四车同时运行均未验证`
}

export function createBsmMonitor(deps = { api, readBsm, readBsmExport }) {
  const engine = ref<EngineStatus | null>(null), sample = ref<BsmSample | null>(null)
  const loading = ref(false), error = ref(''), exporting = ref(false), observedAt = ref<string | null>(null)
  const limit = ref(100)
  let disposed = false, inFlight = false, timer: ReturnType<typeof setTimeout> | null = null
  const controller = new AbortController()
  async function refresh() {
    if (disposed || inFlight || exporting.value) return
    inFlight = true; loading.value = true
    try {
      const before = await deps.api.getEngineStatus()
      if (disposed) return
      if (bsmSourceKey(before) !== bsmSourceKey(engine.value)) sample.value = null
      engine.value = before
      if (!before.connected) { sample.value = null; error.value = ''; return }
      const value = await deps.readBsm(limit.value, controller.signal)
      const after = await deps.api.getEngineStatus()
      if (disposed) return
      if (bsmSourceKey(before) !== bsmSourceKey(after)) { engine.value = after; sample.value = null; throw new Error('观察上下文已切换，丢弃本次读取后重试；缓冲记录的Run归属仍未验证') }
      engine.value = after; sample.value = value; error.value = ''
      observedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
    } catch (cause) {
      if (!disposed) { error.value = String(cause instanceof Error ? cause.message : cause); sample.value = null }
    } finally { inFlight = false; if (!disposed) loading.value = false }
  }
  function schedule() { if (!disposed) timer = setTimeout(async () => { await refresh(); schedule() }, 3000) }
  async function mount() { await refresh(); schedule() }
  async function exportData(format: 'json' | 'csv'): Promise<{ blob: Blob; filename: string } | null> {
    if (disposed || exporting.value || !sample.value?.records.length || !engine.value?.connected) return null
    exporting.value = true
    try {
      const source = bsmSourceKey(engine.value)
      const before = await deps.api.getEngineStatus()
      if (disposed) return null
      if (source !== bsmSourceKey(before)) throw new Error('观察上下文已变化，请刷新后重新导出')
      const blob = await deps.readBsmExport(format, controller.signal)
      const after = await deps.api.getEngineStatus()
      if (disposed) return null
      if (source !== bsmSourceKey(after)) throw new Error('导出期间观察上下文变化，已取消下载')
      error.value = ''
      const adapter = before.adapter.replace(/[^\w-]/g, '_')
      const readTime = new Date().toISOString().replace(/[:.]/g, '-')
      return { blob, filename: `bsm-${adapter}-buffer-${readTime}.${format}` }
    } catch (cause) { if (!disposed) error.value = String(cause instanceof Error ? cause.message : cause); return null }
    finally { if (!disposed) exporting.value = false }
  }
  function dispose() { disposed = true; if (timer) clearTimeout(timer); controller.abort() }
  return { engine, sample, loading, error, exporting, observedAt, limit, refresh, mount, exportData, dispose }
}
