import { getApiActor, type Envelope } from '../../../shared/http/index'

export interface TimingSummary {
  count?: number
  meanMs?: number | null
  maxMs?: number | null
  minMs?: number | null
}

export interface PrecisionReport {
  source: string
  status?: 'incomplete'
  measurementStatus?: 'not_measured'
  runId?: string | null
  frameId?: number | null
  generatedAt?: string
  timing?: { stepComputeMs?: TimingSummary; commandLatencyMs?: TimingSummary; frameRateNote?: string } | null
  bsm?: { vutCount: number; vehicleIds: string[]; records: number; note?: string }
}

/** This module only adds typed reads for existing endpoints missing from api.ts. */
export async function readEnvelope<T>(path: string, signal?: AbortSignal): Promise<T> {
  const actor = getApiActor()
  let response: Response
  try {
    response = await fetch(path, { signal, headers: actor ? { 'X-AW-User': actor } : {} })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new Error('后端不可达')
  }
  let value: Envelope<T>
  try { value = await response.json() as Envelope<T> } catch { throw new Error(`接口返回非 JSON（HTTP ${response.status}）`) }
  if (!response.ok || value.code !== 0) throw new Error(value.message || `HTTP ${response.status}`)
  return value.data
}

export const getPrecisionReport = (signal?: AbortSignal) => readEnvelope<PrecisionReport>('/api/v1/precision/report', signal)
