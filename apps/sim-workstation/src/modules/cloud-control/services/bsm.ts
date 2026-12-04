import { getApiActor, type Envelope } from '../../../api'
import { readEnvelope } from '../../closed-loop/services/precision'

export interface BsmRecord {
  frameId: number
  simTime: number
  vehicleId: string
  x: number
  y: number
  headingDeg: number
  speed: number
  accel: number
}
export interface BsmSample { vehicleIds: string[]; count: number; records: BsmRecord[] }
export async function readBsm(limit: number, signal?: AbortSignal): Promise<BsmSample> {
  if (![100, 500, 1000].includes(limit)) throw new Error('样本条数仅支持100、500、1000')
  const data = await readEnvelope<BsmSample>(`/api/v1/precision/bsm?limit=${limit}`, signal)
  if (!data || !Array.isArray(data.records) || !Array.isArray(data.vehicleIds)
    || !Number.isInteger(data.count) || data.count < data.records.length
    || !data.vehicleIds.every(id => typeof id === 'string')
    || !data.records.every(record => !!record && typeof record === 'object' && typeof record.vehicleId === 'string')) throw new Error('BSM接口返回结构不完整')
  return data
}
export async function readBsmExport(format: 'json' | 'csv', signal?: AbortSignal): Promise<Blob> {
  const actor = getApiActor()
  const response = await fetch(`/api/v1/precision/bsm/export?format=${format}`, {
    signal, headers: actor ? { 'X-AW-User': actor } : {},
  })
  if (format === 'json' || !response.ok) {
    let body: Envelope<BsmSample>
    try { body = await response.json() as Envelope<BsmSample> } catch { throw new Error(`导出返回格式错误（HTTP ${response.status}）`) }
    if (!response.ok || body.code !== 0) throw new Error(body.message || `导出失败（HTTP ${response.status}）`)
    if (!Array.isArray(body.data?.records)) throw new Error('BSM导出缺少报文记录')
    return new Blob([JSON.stringify(body.data, null, 2)], { type: 'application/json;charset=utf-8' })
  }
  if (!response.headers.get('content-type')?.includes('text/csv')) throw new Error('BSM导出返回了非CSV数据')
  return response.blob()
}
