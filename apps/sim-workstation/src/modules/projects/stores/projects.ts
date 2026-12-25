/**
 * src/modules/projects/stores/projects.ts — P16 管理业务：项目 store。
 * 后端为唯一事实源（GET/POST/PUT/archive/DELETE /api/v1/projects）。
 * 加载失败保留旧列表（error 只记不清空）；写操作失败抛错，由调用方 toast 透传。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/index'
import type { Project, ProjectCreateInput, ProjectDetail, ProjectUpdateInput } from '../contracts/index'

export function projectStatusLabel(status: string): string {
  if (status === 'archived') return '已归档'
  if (status === 'active') return '进行中'
  return status || '未知'
}

export const useProjectsStore = defineStore('projects', () => {
  const items = ref<Project[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)
  const selectedId = ref<string | null>(null)
  const detail = ref<ProjectDetail | null>(null)

  const selected = computed(() => items.value.find((p) => p.id === selectedId.value) ?? null)

  async function load(status?: string): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const res = await api.listProjects(status)
      items.value = res.projects ?? []
      if (selectedId.value && !items.value.some((p) => p.id === selectedId.value)) {
        selectedId.value = null
        detail.value = null
      }
    } catch (e) {
      // 加载失败保留旧列表（交互规则），只记错误。
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  let detailRequest = 0
  async function loadDetail(id: string): Promise<ProjectDetail> {
    const request = ++detailRequest
    select(id)
    const res = await api.getProject(id)
    if (res.id !== id) throw new Error('项目详情与所选项目不匹配')
    if (request === detailRequest && selectedId.value === id) detail.value = res
    return res
  }

  function select(id: string | null): void {
    selectedId.value = id
    if (detail.value?.id !== id) detail.value = null
  }

  async function create(input: ProjectCreateInput): Promise<Project> {
    const created = await api.createProject(input)
    items.value = [...items.value, created]
    return created
  }

  async function update(id: string, input: ProjectUpdateInput): Promise<Project> {
    const updated = await api.updateProject(id, input)
    items.value = items.value.map((p) => (p.id === id ? updated : p))
    if (detail.value?.id === id) detail.value = { ...detail.value, ...updated }
    return updated
  }

  async function archive(id: string): Promise<Project> {
    const archived = await api.archiveProject(id)
    items.value = items.value.map((p) => (p.id === id ? archived : p))
    if (detail.value?.id === id) detail.value = { ...detail.value, status: archived.status }
    return archived
  }

  async function remove(id: string): Promise<void> {
    await api.deleteProject(id)
    items.value = items.value.filter((p) => p.id !== id)
    if (selectedId.value === id) {
      selectedId.value = null
      detail.value = null
    }
  }

  return { items, loading, error, selectedId, detail, selected, load, loadDetail, select, create, update, archive, remove }
})
