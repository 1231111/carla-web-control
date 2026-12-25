/**
 * src/modules/resource-library/stores/resourceLibrary.ts — P16 管理业务：资源库 store。
 * 能力 capabilities 由后端从真实配置派生，前端只展示不编造。
 * vehicle 显示模型名/尺寸/是否真实模型（bus 明确标“程序化模型，无真实 GLB”）；
 * sensor 显示 CARLA 支持等级；
 * environment 显示天气与摩擦说明。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/index'
import type { ManagedResource, ResourceCreateInput, ResourceDetail, ResourceType, ResourceUpdateInput } from '../contracts/index'

export function resourceTypeLabel(type: string): string {
  if (type === 'vehicle') return '车辆'
  if (type === 'sensor') return '传感器'
  if (type === 'environment') return '环境'
  return type || '未知'
}

/** 能力摘要（只展示后端派生的 capabilities，不另造数据）。 */
export function resourceCapabilitySummary(res: ManagedResource): string {
  const caps = res.capabilities ?? {}
  if (res.type === 'vehicle') {
    const label = typeof caps.label === 'string' ? caps.label : String(caps.model ?? '')
    const size =
      typeof caps.lengthM === 'number' && typeof caps.widthM === 'number'
        ? `${caps.lengthM}×${caps.widthM} m`
        : '尺寸因蓝图而异'
    const real = caps.engine === 'carla' ? 'CARLA 蓝图' : '仅场景编辑预览'
    const note = typeof caps.note === 'string' ? `（${caps.note}）` : ''
    const profile = caps.physicsProfile
    const kind = profile && typeof profile === 'object' && 'sourceKind' in profile ? profile.sourceKind : undefined
    const origin = kind === 'carla-native' ? '原生参数记录' : kind === 'reference' ? '参考参数记录' : ''
    return `${label} · ${size} · ${real}${note}` + (origin ? ` · ${origin}（未标定）` : '')
  }
  if (res.type === 'sensor') {
    const carla = caps.carla === 'supported' ? '支持' : caps.carla === 'partial' ? '部分支持'
      : caps.carla === 'unsupported' ? '不支持' : '待核验'
    const note = typeof caps.note === 'string' && !/demo/i.test(caps.note) ? `（${caps.note}）` : ''
    return `${caps.sensorType ?? ''} · CARLA ${carla}${note}`
  }
  const weather = typeof caps.weather === 'string' ? caps.weather : ''
  const note = typeof caps.note === 'string' && !/demo/i.test(caps.note) ? `（${caps.note}）` : ''
  return `${weather} · ${caps.supportsFriction === true && !/demo/i.test(String(caps.note)) ? '支持运行时摩擦配置' : '摩擦系数仅保存配置'}${note}`
}

export const useResourceLibraryStore = defineStore('resource-library', () => {
  const items = ref<ManagedResource[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)
  const selectedId = ref<string | null>(null)
  const detail = ref<ResourceDetail | null>(null)
  const typeFilter = ref<ResourceType | ''>('')
  let loadSequence = 0
  let detailSequence = 0

  const selected = computed(() => items.value.find((r) => r.id === selectedId.value) ?? null)

  async function load(type?: ResourceType): Promise<void> {
    const sequence = ++loadSequence
    typeFilter.value = type || ''
    loading.value = true
    error.value = null
    try {
      const res = await api.listResources(type)
      if (sequence !== loadSequence) return
      items.value = res.resources ?? []
      if (selectedId.value && !items.value.some((r) => r.id === selectedId.value)) {
        selectedId.value = null
        detail.value = null
      }
    } catch (e) {
      if (sequence !== loadSequence) return
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      if (sequence === loadSequence) loading.value = false
    }
  }

  async function loadDetail(id: string): Promise<ResourceDetail> {
    const sequence = ++detailSequence
    const res = await api.getResource(id)
    if (sequence === detailSequence) {
      detail.value = res
      selectedId.value = id
    }
    return res
  }

  function select(id: string | null): void {
    detailSequence++
    selectedId.value = id
    if (!id) detail.value = null
  }

  async function create(input: ResourceCreateInput): Promise<ManagedResource> {
    const created = await api.createResource(input)
    items.value = [...items.value, created]
    return created
  }

  /** 改 config 自动升版（后端），history 留旧版；返回含新 version 的记录。 */
  async function update(id: string, input: ResourceUpdateInput): Promise<ManagedResource> {
    const updated = await api.updateResource(id, input)
    items.value = items.value.map((r) => (r.id === id ? updated : r))
    if (detail.value?.id === id) {
      detail.value = { ...detail.value, ...updated, referenceCount: detail.value.referenceCount, referencedBy: detail.value.referencedBy }
    }
    return updated
  }

  async function remove(id: string): Promise<void> {
    await api.deleteResource(id)
    items.value = items.value.filter((r) => r.id !== id)
    if (selectedId.value === id) {
      selectedId.value = null
      detail.value = null
    }
  }

  async function exportOne(id: string): Promise<void> {
    await api.exportResource(id)
  }

  async function importOne(body: Record<string, unknown>): Promise<ManagedResource> {
    const imported = await api.importResource(body)
    items.value = [...items.value, imported]
    return imported
  }

  return {
    items, loading, error, selectedId, detail, typeFilter, selected,
    load, loadDetail, select, create, update, remove, exportOne, importOne,
  }
})
