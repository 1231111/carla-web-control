import { computed, onBeforeUnmount, onMounted, ref, shallowRef, type Ref } from 'vue'
import { api } from '../api/index'
import { ApiResponseError } from '../../../shared/http/index'
import { type OpenDriveLoadReceipt, type StandardSceneFile } from '../../scenarios/contracts/index'
import { confirmDialog } from '../../../shared/components'
import { fetchEngineGateway } from './engineGateway'

// Both workstation entry points must share one pending request per tab.
const pendingKey = 'aistar.opendrive.pending.v1'
const pollIntervalMs = 1500
const automaticCheckWindowMs = 60000
const rejectedBeforeLoad = new Set(['opendrive_execution_disabled', 'opendrive_gateway_unsupported',
  'gateway_busy', 'gateway_execution_key', 'gateway_configuration', 'gateway_execution_unreachable'])
type Source = Pick<StandardSceneFile, 'format' | 'id' | 'fileName'>
type Claim = { sha256: string; requestId: string; worldBefore?: string; gatewayId?: string; exact?: boolean }
type Options = {
  worldId: () => string | null | undefined
  locked: () => boolean
  message: Ref<string>
  error: Ref<string>
  changed: (world: NonNullable<OpenDriveLoadReceipt['world']>) => void
  exactSource?: { sha256: string; prepare: (signal: AbortSignal) => Promise<void> }
}

export function useOpenDriveLoad(options: Options) {
  const { error, message, exactSource } = options
  const pending = shallowRef<Claim | null>(null)
  const loadingMap = ref(false), checking = ref(false)
  const mapLocked = computed(() => loadingMap.value || !!pending.value)
  let controller: AbortController | undefined, poll: ReturnType<typeof setTimeout> | undefined
  let deadline = 0, alive = true

  function finish(request: Claim) {
    const stored = JSON.parse(sessionStorage.getItem(pendingKey) ?? 'null')
    if (stored?.requestId !== request.requestId || stored.sha256 !== request.sha256) {
      throw new Error('本地加载记录不一致，请按原请求核对。')
    }
    sessionStorage.removeItem(pendingKey)
    pending.value = null
    deadline = 0
    clearTimeout(poll)
  }

  function schedule() {
    clearTimeout(poll)
    const now = performance.now()
    if (!deadline) deadline = now + automaticCheckWindowMs
    if (now + pollIntervalMs >= deadline) {
      message.value = ''
      error.value = '仍未确认加载结果。可按原请求继续只读核对。'
      return
    }
    poll = setTimeout(() => void checkMap(), pollIntervalMs)
  }

  async function receive(row: OpenDriveLoadReceipt, request: Claim, signal: AbortSignal) {
    if (!alive || signal.aborted) return
    if (row?.requestId !== request.requestId || row.sha256 !== request.sha256
        || !['pending', 'running', 'succeeded', 'rejected', 'unknown'].includes(row.status)) {
      throw new Error('路网加载回执与原请求不一致，请只读核对。')
    }
    message.value = ''
    if (row.status === 'succeeded') {
      const world = row.world
      if (!world?.worldId || world.worldId === request.worldBefore || !world.mapName
          || !/^[a-f0-9]{64}$/.test(world.opendriveSha256) || !row.operationId || row.code !== null) {
        throw new Error('新世界回执不完整，请按原请求只读核对。')
      }
      if (exactSource) {
        if (world.opendriveSha256 !== exactSource.sha256) throw new Error('实测地图摘要与制动试验场不一致，已禁止开始测试。')
        const { session } = await fetchEngineGateway(signal)
        if (!alive || signal.aborted) return
        if (session.gatewayId !== request.gatewayId || session.source.worldId !== world.worldId) {
          throw new Error('网关尚未确认对应的新世界。')
        }
      }
      finish(request)
      message.value = `CARLA 已生成地图「${world.mapName}」，世界 ${world.worldId}。`
      options.changed(world)
    } else if (row.status === 'rejected' && row.world === null) {
      finish(request)
      error.value = `路网加载被拒绝${row.code ? `（${row.code}）` : ''}。`
    } else {
      if (row.status === 'unknown') error.value = `路网加载结果待核对${row.code ? `（${row.code}）` : ''}。`
      else message.value = 'CARLA 正在生成路网。'
      schedule()
    }
  }

  async function checkMap() {
    const request = pending.value
    if (!request || checking.value || loadingMap.value) return
    clearTimeout(poll)
    checking.value = true
    error.value = ''
    const owned = new AbortController()
    controller = owned
    try {
      const row = await api.getOpenDriveLoad(request.sha256, request.requestId, owned.signal)
      await receive(row, request, owned.signal)
    } catch (cause) {
      if (alive && !owned.signal.aborted) {
        message.value = ''
        error.value = `尚未确认加载结果。 ${cause instanceof Error ? cause.message : ''}`
        if (!(cause instanceof ApiResponseError) || [429, 502, 503, 504].includes(cause.status)) schedule()
      }
    } finally { checking.value = false }
  }

  function checkMapManually() {
    deadline = 0
    return checkMap()
  }

  async function loadMap(source: Source) {
    const worldBefore = options.worldId()
    if (options.locked() || !worldBefore || mapLocked.value || source.format !== 'OpenDRIVE'
        || (exactSource && source.id !== exactSource.sha256)) return
    loadingMap.value = true
    const owned = new AbortController()
    controller = owned
    const unchanged = () => alive && !owned.signal.aborted && !options.locked() && options.worldId() === worldBefore
    try {
      if (sessionStorage.getItem(pendingKey) !== null) throw new Error('另有加载记录，请先核对原请求。')
      const confirmed = await confirmDialog({ title: exactSource ? '替换当前世界为制动试验场' : '加载 OpenDRIVE 路网', confirmText: '替换并加载',
        message: `将用「${source.fileName}」替换当前 CARLA 世界 ${worldBefore}。现有车辆、传感器和交通参与者将被移除，无法原样恢复。`
          + (exactSource ? '加载后需重新创建 Model 3，不会自动驾驶。' : '') })
      if (!confirmed || !unchanged()) return
      error.value = ''; message.value = ''
      if (exactSource) await exactSource.prepare(owned.signal)
      if (!unchanged()) return
      const { session } = await fetchEngineGateway(owned.signal)
      if (!unchanged()) return
      if (session.source.worldId !== worldBefore) throw new Error('CARLA 世界已变化，请刷新后重新选择。')
      if (sessionStorage.getItem(pendingKey) !== null) throw new Error('另有加载记录，请先核对原请求。')
      const request: Claim = { sha256: source.id, requestId: crypto.randomUUID(), worldBefore, gatewayId: session.gatewayId,
        ...(exactSource ? { exact: true } : {}) }
      const expectedGateway = { gatewayId: session.gatewayId, source: session.source,
        sensors: session.sensors.map(({ kind, sensorId, parentId, generation }) => ({ kind, sensorId, parentId, generation })) }
      sessionStorage.setItem(pendingKey, JSON.stringify(request))
      pending.value = request
      let row: OpenDriveLoadReceipt
      try {
        row = await api.loadOpenDrive(source.id, { requestId: request.requestId, expectedGateway }, owned.signal)
      } catch (cause) {
        if (alive && cause instanceof ApiResponseError && ([400, 403, 404, 409, 413, 422].includes(cause.status)
            || cause.status === 503 && rejectedBeforeLoad.has(cause.message))) finish(request)
        throw cause
      }
      await receive(row, request, owned.signal)
    } catch (cause) {
      if (alive && !owned.signal.aborted) {
        error.value = (pending.value ? '尚未确认加载结果，请按原请求只读核对。' : '') + (cause instanceof Error ? cause.message : String(cause))
        if (pending.value) schedule()
      }
    } finally { loadingMap.value = false }
  }

  onMounted(() => {
    try {
      const saved = JSON.parse(sessionStorage.getItem(pendingKey) ?? 'null')
      if (!saved || Boolean(saved.exact) !== Boolean(exactSource)) return
      if (typeof saved.requestId !== 'string' || !/^[a-f0-9]{64}$/.test(saved.sha256)
          || (exactSource && (saved.sha256 !== exactSource.sha256 || !saved.worldBefore || !saved.gatewayId))) {
        throw new Error('原加载记录不完整。')
      }
      pending.value = saved
      void checkMap()
    } catch { error.value = '无法核实本地加载记录，未发送地图请求。' }
  })
  onBeforeUnmount(() => { alive = false; controller?.abort(); clearTimeout(poll) })
  return { pending, mapLocked, loadingMap, checking, loadMap, checkMapManually }
}
