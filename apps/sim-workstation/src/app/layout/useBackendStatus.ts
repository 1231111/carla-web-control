import { onMounted, onUnmounted, ref } from 'vue'
import { api } from '../../api'
import { useAppStore } from '../stores/app'

export function useBackendStatus(pollIntervalMs = 10000) {
  const app = useAppStore()
  const status = ref<{ state: 'checking' | 'online' | 'offline'; checkedAt?: string; error?: string }>({ state: 'checking' })
  let timer: ReturnType<typeof setTimeout> | undefined
  const controller = new AbortController()
  const { signal } = controller
  async function observe() {
    try {
      const result = await api.getEngineStatus(signal)
      if (signal.aborted) return
      if (typeof result?.status !== 'string') throw new Error('服务状态格式无效')
      const record = result.runRecord
      const model = record?.executionBinding?.algorithm?.snapshot
      app.run = record ? { id: record.id, runId: record.runId, engine: record.engine,
        algorithmVersionId: record.algorithmVersionId, dynamicsModel: record.dynamicsModel,
        algorithmVersion: model && model.id === record.algorithmVersionId && typeof model.version === 'number' ? model.version : undefined,
      } : null
      app.runState = result.runRecord?.state ?? (result.status === 'idle' ? 'idle' : null)
      status.value = { state: 'online', checkedAt: new Date().toLocaleTimeString('zh-CN', { hour12: false }) }
    } catch (error) {
      if (signal.aborted) return
      app.run = null
      app.runState = null
      status.value = { state: 'offline', error: error instanceof Error ? error.message : String(error) }
    }
    timer = setTimeout(observe, pollIntervalMs)
  }
  onMounted(observe)
  onUnmounted(() => { controller.abort(); clearTimeout(timer); app.run = null; app.runState = null })
  return { status }
}
