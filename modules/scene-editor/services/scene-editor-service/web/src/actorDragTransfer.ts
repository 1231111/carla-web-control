/** Drag only a precise asset reference; the receiver verifies the original again. */
export const ACTOR_DRAG_MIME = 'application/x-aw-hil-actor-asset-reference'
export interface ActorDragReference {
  assetId: string
  version: number
  role: 'ego' | 'traffic' | 'static'
  sourceSha256: string
}
const SCHEMA = 'aw-hil.actor-drag/1'
const MAX_BYTES = 1024
const ID = /^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/
const SHA = /^[0-9a-f]{64}$/
const FIELDS = ['assetId', 'version', 'role', 'sourceSha256']
// A flat shape prevents duplicate/escaped keys and nested data from being
// interpreted differently by the sender and receiver. Member order is free.
const MEMBER = '"(?:schemaVersion|assetId|version|role|sourceSha256)"\\s*:\\s*(?:"[^"\\\\]*"|(?:0|[1-9][0-9]*))'
const PAYLOAD = new RegExp('^\\s*\\{\\s*' + MEMBER + '(?:\\s*,\\s*' + MEMBER + ')*\\s*\\}\\s*$')

function reference(value: unknown): ActorDragReference | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const row = value as Record<string, unknown>
  if (Object.keys(row).length !== FIELDS.length || !FIELDS.every(key => Object.prototype.hasOwnProperty.call(row, key))
      || typeof row.assetId !== 'string' || !ID.test(row.assetId)
      || typeof row.version !== 'number' || !Number.isSafeInteger(row.version) || row.version <= 0
      || typeof row.role !== 'string' || !['ego', 'traffic', 'static'].includes(row.role)
      || typeof row.sourceSha256 !== 'string' || !SHA.test(row.sourceSha256)) return null
  return { assetId: row.assetId, version: row.version, role: row.role as ActorDragReference['role'], sourceSha256: row.sourceSha256 }
}

export function writeActorDrag(dataTransfer: DataTransfer, value: ActorDragReference): void {
  const checked = reference(value)
  if (!checked) throw new Error('参与者拖拽资产版本或摘要无效')
  dataTransfer.setData(ACTOR_DRAG_MIME, JSON.stringify({ schemaVersion: SCHEMA, ...checked }))
  dataTransfer.effectAllowed = 'copy'
}

/** Dragover exposes formats, while payload access is protected until drop. */
export function hasActorDrag(dataTransfer: DataTransfer): boolean {
  try { return Array.from(dataTransfer.types).includes(ACTOR_DRAG_MIME) }
  catch { return false }
}

export function readActorDrag(dataTransfer: DataTransfer): ActorDragReference | null {
  try {
    if (Array.from(dataTransfer.types).filter(type => type === ACTOR_DRAG_MIME).length !== 1) return null
    const raw = dataTransfer.getData(ACTOR_DRAG_MIME)
    if (typeof raw !== 'string' || raw.length > MAX_BYTES || new TextEncoder().encode(raw).length > MAX_BYTES || !PAYLOAD.test(raw)) return null
    const keys = [...raw.matchAll(/"(schemaVersion|assetId|version|role|sourceSha256)"\s*:/g)].map(match => match[1])
    if (keys.length !== 5 || new Set(keys).size !== 5) return null
    const { schemaVersion, ...value } = JSON.parse(raw)
    return schemaVersion === SCHEMA ? reference(value) : null
  } catch { return null }
}
