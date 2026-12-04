import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import type { LiveObject } from '../models/merge'
import { currentGatewaySource, sameGatewaySource } from './engineGateway'
import { carlaParticipantsApi, ParticipantNotSubmitted, type ParticipantBatch, type ParticipantGateway,
  type ParticipantKind, type ParticipantObservation, type ParticipantPlan } from './carlaParticipants'

export interface ParticipantPanelInputs {
  mode: ParticipantKind; status: LiveObject | null; sensorFeed?: LiveObject | null; statusReceivedAtMs?: number; locked: boolean
}
// Both tabs, and later mounts in this SPA, retain the identity of an uncertain
// submitted write. Changing tabs must not open a second write path.
export const participantOperations = {
  pending: shallowRef<{ requestId: string; planId: string; gateway: ParticipantGateway } | null>(null),
}
export function useCarlaParticipants(read: () => ParticipantPanelInputs, changed: () => void) {
  const observation = shallowRef<ParticipantObservation | null>(null)
  const loading = ref(false), writing = ref(false), error = ref(''), message = ref(''), now = ref(performance.now())
  const pending = participantOperations.pending
  let disposed = false, generation = 0, readController: AbortController | null = null, writeController: AbortController | null = null
  let clock: ReturnType<typeof setInterval> | undefined, poll: ReturnType<typeof setTimeout> | undefined
  const source = computed(() => currentGatewaySource(read().status, read().sensorFeed ?? null, read().statusReceivedAtMs ?? 0, Math.max(now.value, performance.now())))
  const sourceKey = computed(() => JSON.stringify(source.value))
  const sameSource = computed(() => !!(observation.value && source.value && sameGatewaySource(observation.value.source, source.value)))
  const batches = computed(() => observation.value?.plans.filter(item => item.kind === read().mode) ?? [])
  const blockReason = computed(() => read().locked ? '统一Run持有或核验世界控制权，参与者写入已禁用。'
    : pending.value ? '上次执行结果尚未确认；仅允许只读对账，不会自动重发。'
      : !source.value ? '等待当前真实世界来源与健康状态，草稿可继续编辑。'
        : !observation.value ? '请刷新核对当前网关的真实参与者能力。'
          : !sameSource.value ? '网关与当前真实世界来源不符，请刷新核对。'
            : !observation.value.capabilities[read().mode] ? '当前网关尚未提供此项执行能力。' : '')
  const canWrite = computed(() => !disposed && !writing.value && !blockReason.value)
  const activeCount = computed(() => observation.value?.plans.filter(item => item.actorIds.length > 0 && !['stopped', 'source_changed'].includes(item.state)).length ?? 0)
  const canApply = computed(() => canWrite.value && activeCount.value < 4)
  const canStop = (batch: ParticipantBatch) => canWrite.value && batch.actorIds.length > 0 && batch.state !== 'source_changed'
  function accept(value: ParticipantObservation) {
    observation.value = value
    const unknown = pending.value
    if (unknown && value.gatewayId === unknown.gateway.gatewayId) {
      const receipt = value.plans.find(item => item.planId === unknown.planId && item.lastRequestId === unknown.requestId)
      if (receipt && (sameGatewaySource(value.source, unknown.gateway.source) || receipt.state === 'source_changed')) {
        pending.value = null
        if (receipt.error || receipt.state === 'failed' || receipt.state === 'source_changed') error.value = receipt.error || '批次执行未成功，请检查真实结果。'
        else { error.value = ''; message.value = '已只读确认上次请求的实际批次状态。' }
      }
    }
  }
  async function refresh() {
    if (disposed || loading.value || writing.value) return
    const owned = new AbortController(), version = generation
    readController = owned; loading.value = true
    if (!pending.value) error.value = ''
    try {
      const value = await carlaParticipantsApi.observe(owned.signal)
      if (!disposed && generation === version && readController === owned && !owned.signal.aborted) accept(value)
    } catch (cause) {
      if (!disposed && generation === version && !owned.signal.aborted) error.value = cause instanceof Error ? cause.message : String(cause)
    } finally { if (readController === owned) { readController = null; if (!disposed) loading.value = false } }
  }
  async function execute(plan: ParticipantPlan | ParticipantBatch) {
    const applying = 'blueprint' in plan
    if (applying ? !canApply.value : !canStop(plan as ParticipantBatch)) return
    const initial = observation.value!
    const gateway = { gatewayId: initial.gatewayId, source: { ...initial.source } }
    const requestId = crypto.randomUUID(), planId = applying ? requestId : (plan as ParticipantBatch).planId
    const owned = new AbortController(), version = generation
    readController?.abort(); readController = null; loading.value = false
    writeController = owned; writing.value = true; error.value = ''; message.value = ''
    // Keep the submitted identity even if the page source changes during a write.
    pending.value = { requestId, planId, gateway }
    try {
      const value = applying
        ? await carlaParticipantsApi.apply(requestId, gateway, plan as ParticipantPlan, owned.signal)
        : await carlaParticipantsApi.stop(requestId, gateway, planId, owned.signal)
      if (disposed || generation !== version || owned.signal.aborted) return
      accept(value)
      const batch = value.plans.find(item => item.planId === planId)!
      if (batch.error || batch.state === 'failed' || batch.state === 'source_changed') error.value = batch.error || '实际批次执行失败，请检查结果并清理残留Actor。'
      else message.value = applying ? '已取得真实批次回执；创建数量和运行状态见下方。' : '已取得本批停止与清理回执。'
      changed()
    } catch (cause) {
      if (disposed) return
      if (cause instanceof ParticipantNotSubmitted) pending.value = null
      if (generation === version && !owned.signal.aborted) error.value = cause instanceof Error ? cause.message : String(cause)
    } finally { if (writeController === owned) { writeController = null; if (!disposed) writing.value = false } }
  }
  function schedule() {
    if (disposed) return
    poll = setTimeout(async () => {
      if (pending.value || observation.value?.plans.some(item => item.state === 'running')) await refresh()
      schedule()
    }, 2000)
  }
  watch([sourceKey, () => read().mode], ([next, mode], [previous, beforeMode]) => {
    if (next === previous && mode === beforeMode) return
    generation++; readController?.abort(); writeController?.abort(); observation.value = null
    readController = null; loading.value = false; message.value = ''
    if (previous !== 'null') error.value = '真实来源已变化或断线；已停止继续发送，草稿已保留。'
  }, { flush: 'sync' })
  watch(() => read().locked, locked => {
    if (locked) { generation++; writeController?.abort() }
  }, { flush: 'sync' })
  onMounted(() => { void refresh(); schedule(); clock = setInterval(() => { now.value = performance.now() }, 500) })
  onBeforeUnmount(() => { disposed = true; generation++; readController?.abort(); writeController?.abort(); if (clock) clearInterval(clock); if (poll) clearTimeout(poll) })
  return { observation, batches, loading, writing, error, message, pending, blockReason, canApply, canStop, activeCount, refresh, execute }
}
