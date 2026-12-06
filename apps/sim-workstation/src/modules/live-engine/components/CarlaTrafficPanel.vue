<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { AwButton, AwInput, AwPanel } from '../../../shared/components'
import type { LiveObject } from '../models/merge'
import { carlaParticipantsApi, validateParticipantPlan, type ParticipantBlueprints, type ParticipantKind, type ParticipantPlan, type PedestrianStep } from '../services/carlaParticipants'
import { useCarlaParticipants } from '../services/useCarlaParticipants'
const props = withDefaults(defineProps<{ mode: ParticipantKind; status: LiveObject | null; locked: boolean;
  sensorFeed?: LiveObject | null; statusReceivedAtMs?: number }>(), { sensorFeed: null, statusReceivedAtMs: 0 })
const emit = defineEmits<{ (event: 'changed'): void }>()
const traffic = reactive({ count: '3', distanceM: '35', spacingM: '12', speedKmh: '20', blueprint: 'vehicle.audi.a2' })
const pedestrian = reactive({ count: '1', distanceM: '35', spacingM: '3', lateralM: '3.2', blueprint: 'walker.pedestrian.0007' })
// Engines differ (CARLA 1.0 dropped vehicle.audi.a2 and walker.pedestrian.0007), so the
// defaults above are only last-resort fallbacks: on mount we read what this world really
// offers and replace a missing default with an existing id of the same family.
const blueprintList = ref<ParticipantBlueprints | null>(null)
const preferBlueprint = (ids: string[], current: string) => ids.includes(current) ? current : (ids.find(id => /audi/i.test(id)) ?? ids[0] ?? current)
let mounted = true
onBeforeUnmount(() => { mounted = false })
onMounted(async () => {
  try {
    const list = await carlaParticipantsApi.blueprints()
    if (!mounted) return
    blueprintList.value = list
    traffic.blueprint = preferBlueprint(list.vehicle, traffic.blueprint)
    pedestrian.blueprint = preferBlueprint(list.pedestrian, pedestrian.blueprint)
  } catch { /* 引擎未连上时保留默认值；执行阶段会给出候选清单 */ }
})
const steps = ref<{ durationS: string; speedMps: string; headingDeg: string }[]>([
  { durationS: '2', speedMps: '0', headingDeg: '0' }, { durationS: '6', speedMps: '1.2', headingDeg: '-90' },
])
const numeric = (value: string) => value.trim() === '' ? Number.NaN : Number(value)
const draft = computed<ParticipantPlan>(() => props.mode === 'traffic' ? { kind: 'traffic', count: numeric(traffic.count), distanceM: numeric(traffic.distanceM),
  spacingM: numeric(traffic.spacingM), speedKmh: numeric(traffic.speedKmh), blueprint: traffic.blueprint.trim() }
  : { kind: 'pedestrians', count: numeric(pedestrian.count), distanceM: numeric(pedestrian.distanceM), spacingM: numeric(pedestrian.spacingM),
    lateralM: numeric(pedestrian.lateralM), blueprint: pedestrian.blueprint.trim(), steps: steps.value.map(step => ({ durationS: numeric(step.durationS), speedMps: numeric(step.speedMps), headingDeg: numeric(step.headingDeg) } as PedestrianStep)) })
const validation = computed(() => validateParticipantPlan(draft.value))
const runtime = useCarlaParticipants(() => props, () => emit('changed'))
const { observation, batches, loading, writing, error, message, pending, blockReason, canApply, activeCount } = runtime
const names = { running: '运行中', completed: '剧本完成 · 行人已停', stopped: '已停止并清理', failed: '执行失败', source_changed: '来源已变化' }
</script>

<template>
  <AwPanel :title="mode === 'traffic' ? '交通流' : '行人剧本'" :subtitle="mode === 'traffic' ? '在当前道路投放由交通管理器驾驶的真实NPC车辆' : '按仿真时间依次执行等待、匀速行走与停止'">
    <div class="participants-panel" :data-testid="`carla-${mode}-panel`">
      <div class="actions"><AwButton data-testid="participants-refresh" :disabled="loading || writing" @click="runtime.refresh">{{ loading ? '核对中…' : '刷新 / 只读对账' }}</AwButton><span class="hint">实际能力：{{ observation ? observation.capabilities[mode] ? '已提供' : '未提供' : '待核对' }}</span></div>
      <p v-if="blockReason" class="warning">{{ blockReason }}</p>
      <p v-if="error" class="error" role="alert">{{ error }}</p><p v-if="message" class="hint" role="status">{{ message }}</p>
      <p v-if="pending" class="warning" data-testid="participants-pending">请求 {{ pending.requestId }} 结果待确认；仅通过GET核对，禁止再次投放。</p>
      <template v-if="mode === 'traffic'">
        <div class="draft-grid">
        <label>车辆数量（1–20）<AwInput v-model="traffic.count" type="number" aria-label="交通车辆数量" data-testid="traffic-count" /></label>
        <label>前方距离（5–150 m）<AwInput v-model="traffic.distanceM" type="number" aria-label="交通投放距离" data-testid="traffic-distance" /></label>
        <label>车辆间距（3–30 m）<AwInput v-model="traffic.spacingM" type="number" aria-label="交通车辆间距" /></label>
        <label>目标速度（1–60 km/h）<AwInput v-model="traffic.speedKmh" type="number" aria-label="交通目标速度" data-testid="traffic-speed" /></label>
        <label class="wide">精确车辆蓝图ID<AwInput v-model="traffic.blueprint" aria-label="交通车辆蓝图" /></label>
      </div>
        <p v-if="blueprintList?.vehicle.length" class="hint" data-testid="traffic-blueprint-hint">引擎当前提供 {{ blueprintList.vehicle.length }} 个车辆蓝图，例如 {{ blueprintList.vehicle.slice(0, 3).join(' / ') }}</p>
      </template>
      <template v-else>
        <div class="draft-grid">
          <label>行人数量（1–12）<AwInput v-model="pedestrian.count" type="number" aria-label="剧本行人数量" /></label>
          <label>前方距离（5–150 m）<AwInput v-model="pedestrian.distanceM" type="number" aria-label="行人投放距离" /></label>
          <label>行人间距（1–20 m）<AwInput v-model="pedestrian.spacingM" type="number" aria-label="行人间距" /></label>
          <label>横向偏移（-15–15 m）<AwInput v-model="pedestrian.lateralM" type="number" aria-label="行人横向偏移" /></label>
          <label class="wide">精确行人蓝图ID<AwInput v-model="pedestrian.blueprint" aria-label="剧本行人蓝图" /></label>
        </div>
        <p v-if="blueprintList?.pedestrian.length" class="hint" data-testid="pedestrian-blueprint-hint">引擎当前提供 {{ blueprintList.pedestrian.length }} 个行人蓝图，例如 {{ blueprintList.pedestrian.slice(0, 3).join(' / ') }}</p>
        <ol class="script" aria-label="行人剧本分段">
          <li v-for="(step, index) in steps" :key="index" class="script-step" data-testid="pedestrian-step">
            <strong>第{{ index + 1 }}段</strong>
            <label>时长（0.2–60 s）<AwInput v-model="step.durationS" type="number" :aria-label="`第${index + 1}段时长`" /></label>
            <label>速度（0–4 m/s）<AwInput v-model="step.speedMps" type="number" :aria-label="`第${index + 1}段速度`" /></label>
            <label>方向（-180–180°）<AwInput v-model="step.headingDeg" type="number" :aria-label="`第${index + 1}段方向`" /></label>
            <AwButton :disabled="steps.length === 1" :aria-label="`删除第${index + 1}段`" @click="steps.splice(index, 1)">删除此段</AwButton>
          </li>
        </ol>
        <AwButton data-testid="pedestrian-add-step" :disabled="steps.length >= 12" @click="steps.push({ durationS: '2', speedMps: '0', headingDeg: '0' })">添加等待 / 行走段（最多12段）</AwButton>
        <p class="hint">方向相对投放时自车：0°前方、90°右方、-90°左方。速度0表示等待；末段结束后停止行走。全部行人执行同一剧本，开始时刻由真实仿真时间确认。</p>
      </template>
      <ul v-if="validation.length" class="error" aria-label="参与者草稿校验"><li v-for="issue in validation" :key="issue">{{ issue }}</li></ul>
      <AwButton variant="primary" data-testid="participants-apply" :disabled="!canApply || validation.length > 0" @click="runtime.execute(draft)">{{ writing ? '等待真实回执…' : mode === 'traffic' ? '投放并启动交通流' : '投放并执行行人剧本' }}</AwButton>
      <p class="hint">当前持有Actor的批次 {{ activeCount }}/4。编辑参数、展开页面和刷新不会投放；点击执行后作用于当前真实世界。交通目标速度受道路及交通管理器约束，不等于实测速度。</p>
      <p v-if="!batches.length" class="hint">尚无已确认的{{ mode === 'traffic' ? '交通流' : '行人剧本' }}批次。</p>
      <article v-for="batch in batches" :key="batch.planId" class="batch" data-testid="participant-batch">
        <strong>{{ names[batch.state] }}</strong><span>批次 {{ batch.planId }}</span><span>实际创建 {{ batch.spawned }} / 请求 {{ batch.requested }} · 当前Actor {{ batch.actorIds.length }}</span>
        <span>Actor ID：{{ batch.actorIds.length ? batch.actorIds.join(', ') : '无' }}</span><span v-if="mode === 'pedestrians' && batch.stepIndex !== null">当前段序号（从0计）：{{ batch.stepIndex }}</span>
        <p v-if="batch.error" class="error">{{ batch.error }}</p>
        <AwButton variant="danger" data-testid="participants-stop" :disabled="!runtime.canStop(batch)" @click="runtime.execute(batch)">停止并移除此批参与者</AwButton>
      </article>
      <p class="hint">停止只处理本批Actor。离开或收起页面不会停止真实交通或行人；需要停止时请使用对应批次按钮。</p>
    </div>
  </AwPanel>
</template>

<style scoped>
.participants-panel { display: flex; flex-direction: column; gap: 12px; }.actions { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }.draft-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 12px; }.draft-grid label,.script-step label { display: flex; flex-direction: column; gap: 6px; font-size: 12px; min-width: 0; }.wide { grid-column: 1/-1; }.hint,.warning,.error { margin: 0; font-size: 12px; line-height: 1.7; overflow-wrap: anywhere; }.hint { color: var(--aw-color-text-secondary); }.warning { color: var(--aw-color-warning); }.error { color: var(--aw-color-danger); }.script { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 10px; }.script-step { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 8px; border: 1px solid var(--aw-color-border); padding: 10px; border-radius: 5px; }.script-step strong { grid-column: 1/-1; font-size: 12px; }.batch { display: flex; flex-direction: column; gap: 7px; border: 1px solid var(--aw-color-border); border-radius: 5px; padding: 12px; font-size: 12px; overflow-wrap: anywhere; }.participants-panel :deep(.aw-button) { max-width: 100%; white-space: normal; }
</style>
