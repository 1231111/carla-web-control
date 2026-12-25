/**
 * src/modules/resources/stores/monitoring.ts — P16 管理业务：资源监控 store。
 * 数据全部取自 GET /api/v1/resources/monitoring 的真实值；GPU 不可用时后端
 * 返回 available=false + reason，前端原样展示，不编造数值。
 */
import { ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/index'
import type { Monitoring } from '../contracts/index'

export function gpuLabel(monitoring: Monitoring | null): string {
  if (!monitoring) return '未加载'
  const gpu = monitoring.gpu
  if (!gpu.available) return gpu.reason ?? '本机无 GPU（nvidia-smi 不可用）'
  const mem =
    gpu.memoryTotalMB !== undefined && gpu.memoryUsedMB !== undefined
      ? `显存 ${gpu.memoryUsedMB}/${gpu.memoryTotalMB} MB`
      : '显存未知'
  const util = gpu.utilizationPct !== undefined ? `利用率 ${gpu.utilizationPct}%` : '利用率未知'
  return `${gpu.name ?? 'GPU'} · ${mem} · ${util}`
}

export const useMonitoringStore = defineStore('resources-monitoring', () => {
  const data = ref<Monitoring | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)
  const updatedAt = ref<string | null>(null)

  async function load(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const res = await api.getMonitoring()
      // 形态守卫：缺失任一分区时不把半残数据交给视图（视图直接读 data.node 等），
      // 报错并保留旧数据（与其它 store 的 ?? [] 同一思路）。
      if (!res || !res.node || !res.engine || !res.queue || !res.gpu) {
        throw new Error('监控数据格式异常')
      }
      data.value = res
      updatedAt.value = new Date().toISOString()
    } catch (e) {
      // 加载失败保留旧数据，只记错误。
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  return { data, loading, error, updatedAt, load }
})
