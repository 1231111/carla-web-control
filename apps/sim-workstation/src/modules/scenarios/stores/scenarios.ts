/**
 * src/modules/scenarios/stores/scenarios.ts — P16 管理业务：场景库 store。
 * 列表走既有 listScenarios（P16 扩展 projectId/status 查询参数）；归属项目、
 * 改状态、改资源引用走既有 updateScenario（传了才改）。本页不做场景编辑器，
 * 只做库管理；详情与编辑仍走工作站。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/index'
import type { ScenarioSummary, ScenarioUpdateInput } from '../contracts/index'

export function scenarioStatusLabel(status: string | undefined): string {
  if (status === 'draft') return '草稿'
  if (status === 'active') return '已发布'
  if (status === 'archived') return '已归档'
  return status || '未知'
}

export const useScenariosStore = defineStore('scenarios-library', () => {
  const items = ref<ScenarioSummary[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)
  const selectedId = ref<string | null>(null)
  /** 搜索是前端过滤（名称/编码/分类/标签/地图），项目与状态走后端查询参数。 */
  const search = ref('')

  const selected = computed(() => items.value.find((s) => s.id === selectedId.value) ?? null)

  const filtered = computed(() => {
    const q = search.value.trim().toLowerCase()
    if (!q) return items.value
    return items.value.filter((s) =>
      [s.name, s.code ?? '', s.category ?? '', s.map?.mapId ?? '', ...(s.tags ?? [])]
        .some((field) => field.toLowerCase().includes(q)),
    )
  })

  async function load(params: { projectId?: string; status?: string } = {}): Promise<void> {
    loading.value = true
    error.value = null
    try {
      // '__unassigned' 是前端哨兵：后端无“未分配”查询参数，拉全量后前端过滤。
      const unassignedOnly = params.projectId === '__unassigned'
      const query: { projectId?: string; status?: string } = {}
      if (params.projectId && !unassignedOnly) query.projectId = params.projectId
      if (params.status) query.status = params.status
      const res = await api.listScenarios(query)
      items.value = (res.scenarios ?? []).filter((s) => !unassignedOnly || !s.projectId)
      if (selectedId.value && !items.value.some((s) => s.id === selectedId.value)) {
        selectedId.value = null
      }
    } catch (e) {
      // 加载失败保留旧列表，只记错误。
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  function select(id: string | null): void {
    selectedId.value = id
  }

  /** 只改归属/编码/状态/资源引用四个字段（传了才改，后端校验 400 透传）。 */
  async function updateAssignment(id: string, input: ScenarioUpdateInput): Promise<ScenarioSummary> {
    const updated = await api.updateScenario(id, input)
    items.value = items.value.map((s) => (s.id === id ? updated : s))
    return updated
  }

  return { items, loading, error, selectedId, search, selected, filtered, load, select, updateAssignment }
})
