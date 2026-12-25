/**
 * src/modules/algorithms/stores/algorithms.ts — P16 管理业务：算法 store。
 * 健康文案诚实（只用四种，见 algorithmHealthLabel）：协议选项不等于接入成功，
 * health-check 只做契约结构校验，绝不显示“已连接/正常”。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/index'
import type { Algorithm, AlgorithmCreateInput, AlgorithmHealth, AlgorithmUpdateInput } from '../contracts/index'

export function algorithmHealthLabel(health: AlgorithmHealth | string): string {
  if (health === 'unverified') return '未验证'
  if (health === 'not_connected') return '未接入'
  if (health === 'contract_valid') return '契约已验证，未接入'
  if (health === 'failed') return '校验失败'
  return String(health || '未知')
}

export function algorithmTypeLabel(type: string): string {
  if (type === 'perception') return '感知'
  if (type === 'planning') return '规划'
  if (type === 'control') return '控制'
  if (type === 'end_to_end') return '端到端'
  return '其他'
}

export function algorithmProtocolLabel(protocol: string): string {
  if (protocol === 'process') return '算法进程包'
  if (protocol === 'none') return '无协议（未接入）'
  return protocol.toUpperCase()
}

/** 契约必须是含非空 input/output 对象的结构；前端只做基础校验，详细规则以后端为准。 */
export function validateContractShape(contract: unknown): string | null {
  if (!contract || typeof contract !== 'object' || Array.isArray(contract)) {
    return 'contract: 必须是含 input/output 的对象'
  }
  const c = contract as Record<string, unknown>
  for (const side of ['input', 'output'] as const) {
    const fields = c[side]
    if (!fields || typeof fields !== 'object' || Array.isArray(fields) || Object.keys(fields).length === 0) {
      return `contract: ${side} 必须是非空对象`
    }
  }
  return null
}

export const useAlgorithmsStore = defineStore('algorithms', () => {
  const items = ref<Algorithm[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)
  const selectedId = ref<string | null>(null)
  const checkingId = ref<string | null>(null)

  const selected = computed(() => items.value.find((a) => a.id === selectedId.value) ?? null)

  async function load(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const res = await api.listAlgorithms()
      items.value = res.algorithms ?? []
      if (selectedId.value && !items.value.some((a) => a.id === selectedId.value)) {
        selectedId.value = null
      }
    } catch (e) {
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  function select(id: string | null): void {
    selectedId.value = id
  }

  async function create(input: AlgorithmCreateInput): Promise<Algorithm> {
    const created = await api.createAlgorithm(input)
    items.value = [...items.value, created]
    return created
  }

  /** 改 type/protocol/contract 自动升版并重置 health 为未验证（后端）。 */
  async function update(id: string, input: AlgorithmUpdateInput): Promise<Algorithm> {
    const updated = await api.updateAlgorithm(id, input)
    items.value = items.value.map((a) => (a.id === id ? updated : a))
    return updated
  }

  async function healthCheck(id: string): Promise<Algorithm> {
    checkingId.value = id
    try {
      const res = await api.healthCheckAlgorithm(id)
      items.value = items.value.map((a) => (a.id === id ? res.algorithm : a))
      return res.algorithm
    } finally {
      checkingId.value = null
    }
  }

  return { items, loading, error, selectedId, checkingId, selected, load, select, create, update, healthCheck }
})
