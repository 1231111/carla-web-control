/**
 * src/app/layout/useBackendStatus.ts — P02 管理平台框架：后端连接状态。
 * 用现有 src/api.ts 的 getEngineStatus（GET /api/v1/engine/status）轮询，
 * 不改 api.ts。/health 未经 Vite 代理（只代理 /api 与 /ws），前端无法直访，
 * 故状态区以 engine/status 为准；后端不可达时明确显示离线，永不假装在线。
 */
import { onMounted, onUnmounted, ref } from 'vue'
import { api } from '../../api'

export type BackendConnectionState = 'checking' | 'online' | 'offline'

export interface BackendStatus {
  state: BackendConnectionState
  adapter: string
  engine: string
  engineStatus: string
  checkedAt: string | null
  error: string | null
}

export function useBackendStatus(pollIntervalMs = 10000) {
  const status = ref<BackendStatus>({
    state: 'checking',
    adapter: '',
    engine: '',
    engineStatus: '',
    checkedAt: null,
    error: null,
  })
  let timer: ReturnType<typeof setInterval> | null = null
  let disposed = false

  async function refresh(): Promise<void> {
    try {
      const s = await api.getEngineStatus()
      if (disposed) return
      status.value = {
        state: 'online',
        adapter: s.adapter,
        engine: s.engine,
        engineStatus: s.status,
        checkedAt: new Date().toISOString(),
        error: null,
      }
    } catch (err) {
      if (disposed) return
      status.value = {
        ...status.value,
        state: 'offline',
        checkedAt: new Date().toISOString(),
        error: err instanceof Error ? err.message : String(err),
      }
    }
  }

  function start(): void {
    void refresh()
    if (timer) clearInterval(timer)
    timer = setInterval(() => {
      void refresh()
    }, pollIntervalMs)
  }

  function stop(): void {
    disposed = true
    if (timer) {
      clearInterval(timer)
      timer = null
    }
  }

  onMounted(start)
  onUnmounted(stop)

  return { status, refresh, start, stop }
}
