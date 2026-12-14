import { defineStore } from 'pinia'
import { computed, ref, shallowRef } from 'vue'
import { api } from '../../api'

export const searchKeys = ['tasks', 'scenarios', 'algorithms'] as const
export type SearchKey = typeof searchKeys[number]
export const recordLabels = { tasks: '任务', scenarios: '场景', algorithms: '模型', projects: '项目' }

// Keep only the fields needed for lookup. Never cache algorithm parameters or snapshots.
export interface Entry { id: string; name: string; detail: string; runIds?: string[] }
function directory<T extends { id: string; name: string }>(
  read: (signal: AbortSignal) => Promise<T[]>, detail: (row: T) => string, runIds?: (row: T) => string[],
) {
  const items = shallowRef<Entry[] | null>(null)
  const error = ref('')
  const loading = ref(false)
  let request: AbortController | undefined
  function clear() {
    request?.abort()
    request = undefined
    items.value = null
    error.value = ''
    loading.value = false
  }
  async function load() {
    clear()
    const controller = new AbortController()
    request = controller
    loading.value = true
    try {
      const rows = await read(controller.signal)
      if (controller.signal.aborted) return
      if (!Array.isArray(rows)) throw new Error('业务接口缺少记录列表')
      items.value = rows.map(row => ({ id: row.id, name: row.name, detail: detail(row), runIds: runIds?.(row) }))
    } catch (e) {
      if (!controller.signal.aborted) error.value = e instanceof Error ? e.message : String(e)
    } finally {
      if (!controller.signal.aborted) loading.value = false
    }
  }
  return { items, error, loading, load, clear }
}

export const useCatalogue = defineStore('catalogue', () => {
  const tasks = directory(async signal => (await api.listTestTasks({}, signal)).testTasks, t => t.id, t => t.runIds)
  const scenarios = directory(async signal => (await api.listScenarios({}, signal)).scenarios, s => s.code || s.map?.mapId || s.id)
  const algorithms = directory(async signal => (await api.listAlgorithms(signal)).algorithms, a => 'v' + a.version)
  const projects = directory(async signal => (await api.listProjects(undefined, signal)).projects, p => p.code)
  const searchable = [tasks, scenarios, algorithms]
  const loading = computed(() => searchable.some(s => s.loading.value) || projects.loading.value)
  function clear() { for (const source of [...searchable, projects]) source.clear() }
  function loadSearch() { for (const source of searchable) void source.load() }
  function refresh() { loadSearch(); void projects.load() }
  return { tasks, scenarios, algorithms, projects, loading, clear, refresh, loadSearch }
})
