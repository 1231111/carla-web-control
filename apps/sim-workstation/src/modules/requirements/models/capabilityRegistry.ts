export const capabilityLabels = {
  supported: '支持', partial: '部分支持', unsupported: '不支持', blocked: '阻塞',
} as const
export type CapabilityStatus = keyof typeof capabilityLabels
export interface CapabilityEntry {
  id: string
  clause: string
  version: string
  status: CapabilityStatus
  productPath: string
  engineApplication: string
  readback: string
  evidenceLevel: string
  limitations: string[]
}
export type ExecutionMode = 'single-ai' | 'multi-vut' | 'hil'
export interface CapabilityRegistry {
  version: string
  sha256: string
  productionAccepted: boolean
  capabilities: CapabilityEntry[]
  modes: { id: ExecutionMode; status: CapabilityStatus; reason: string }[]
}

const text = (s: unknown): s is string => typeof s === 'string' && !!s.trim()
const validStatus = (s: unknown) => text(s) && Object.prototype.hasOwnProperty.call(capabilityLabels, s)
export function parseRegistry(value: unknown): CapabilityRegistry {
  const data = value as CapabilityRegistry
  if (!text(data?.version) || !text(data.sha256) || !/^[a-f0-9]{64}$/.test(data.sha256)
      || typeof data.productionAccepted !== 'boolean' || !Array.isArray(data.capabilities)
      || !data.capabilities.length || data.capabilities.some(item => !item
        || ![item.id, item.version, item.clause, item.evidenceLevel, item.engineApplication, item.readback].every(text)
        || !text(item.productPath) || !/^\/[a-z][a-z0-9-]*$/.test(item.productPath)
        || !validStatus(item.status) || !Array.isArray(item.limitations) || !item.limitations.every(text)
        || (item.status !== 'supported' && !item.limitations.length))
      || new Set(data.capabilities.map(item => item.id)).size !== data.capabilities.length
      || !Array.isArray(data.modes) || data.modes.length !== 3
      || !['single-ai', 'multi-vut', 'hil'].every(id => data.modes.some(item =>
        item?.id === id && validStatus(item.status) && text(item.reason)))) {
    throw new Error('能力注册表不完整，请重新读取服务端版本')
  }
  return data
}
