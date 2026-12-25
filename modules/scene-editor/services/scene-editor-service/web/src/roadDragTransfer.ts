/** Drag data identifies a saved original only; the receiver reads its authority again. */
export const ROAD_DRAG_MIME = 'application/x-aw-hil-road-reference'
const SCHEMA = 'aw-hil.road-drag/1'
const SHA = /^[0-9a-f]{64}$/
const MAX_BYTES = 512
// The two allowed scalar members may be reordered or surrounded by whitespace.
// Matching this flat JSON shape also rejects duplicate or escaped member names.
const PAYLOAD = /^\s*\{\s*(?:"schemaVersion"\s*:\s*"aw-hil\.road-drag\/1"\s*,\s*"sha256"\s*:\s*"([0-9a-f]{64})"|"sha256"\s*:\s*"([0-9a-f]{64})"\s*,\s*"schemaVersion"\s*:\s*"aw-hil\.road-drag\/1")\s*\}\s*$/

export function writeRoadDrag(dataTransfer: DataTransfer, sha: string): void {
  if (typeof sha !== 'string' || !SHA.test(sha)) throw new Error('道路拖拽摘要无效')
  dataTransfer.setData(ROAD_DRAG_MIME, JSON.stringify({ schemaVersion: SCHEMA, sha256: sha }))
  dataTransfer.effectAllowed = 'copy'
}

/** Dragover data is browser-protected; inspect its format without reading it. */
export function hasRoadDrag(dataTransfer: DataTransfer): boolean {
  try { return Array.from(dataTransfer.types).includes(ROAD_DRAG_MIME) }
  catch { return false }
}

export function readRoadDrag(dataTransfer: DataTransfer): string | null {
  try {
    if (Array.from(dataTransfer.types).filter(type => type === ROAD_DRAG_MIME).length !== 1) return null
    const raw = dataTransfer.getData(ROAD_DRAG_MIME)
    if (typeof raw !== 'string' || raw.length > MAX_BYTES || new TextEncoder().encode(raw).length > MAX_BYTES) return null
    const match = PAYLOAD.exec(raw)
    return match ? match[1] ?? match[2] : null
  } catch { return null }
}
