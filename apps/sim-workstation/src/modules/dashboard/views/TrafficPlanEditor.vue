<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  speedLimit, trafficActor, trafficBehaviors, trafficModels, trafficTemplate, trafficTemplates,
  type TrafficActor, type TrafficBehavior, type TrafficCategory, type TrafficPlan, type TrafficTemplate,
} from '../../simulation/models/trafficPlan'

const props = defineProps<{ blocked: string; sceneBound: boolean; fleet?: boolean }>()
const emit = defineEmits<{ (e: 'scene'): void }>()
const plan = defineModel<TrafficPlan | null>({ required: true })
const preview = ref<TrafficTemplate>('following')
const index = ref(0)
const display = computed(() => plan.value ?? trafficTemplate(preview.value))
const actors = computed(() => display.value.actors)
const current = computed(() => actors.value[index.value] ?? actors.value[0])
const nextDistance = computed(() => actors.value[actors.value.length - 1].distanceM + 12)
const editable = computed(() => !!plan.value && !props.blocked)
const choose = (key: TrafficTemplate) => {
  preview.value = key
  index.value = 0
  if (editable.value) plan.value = trafficTemplate(key)
}
function toggle() {
  index.value = 0
  if (plan.value) plan.value = null
  else if (!props.blocked) plan.value = trafficTemplate(preview.value)
}
function change(values: Partial<TrafficActor>) {
  if (!editable.value || !plan.value) return
  plan.value = { ...plan.value, actors: actors.value.map((a, i) => i === index.value ? { ...a, ...values } : a) }
}
function setCategory(category: TrafficCategory) {
  const a = current.value
  const next = category === 'pedestrian' ? 'cross' : a.behavior === 'cross' ? 'lead-brake' : a.behavior
  const speedMps = a.speedMps <= speedLimit(category) ? a.speedMps : category === 'pedestrian' ? 1.4 : 3
  change({ category, blueprint: trafficModels[category].blueprint, behavior: next, speedMps })
}
function setBehavior(behavior: TrafficBehavior) {
  change(behavior === 'cruise' ? { behavior, triggerStep: 1, probabilityPct: 100 } : { behavior })
}
function add() {
  if (!plan.value || !editable.value || actors.value.length >= 4 || !(nextDistance.value <= 100)) return
  const row = trafficActor(actors.value.length, 'sedan', 'cruise', nextDistance.value)
  index.value = actors.value.length
  plan.value = { ...plan.value, actors: [...actors.value, row] }
}
function remove() {
  if (!plan.value || !editable.value || actors.value.length === 1) return
  const remaining = actors.value.filter((_, i) => i !== index.value)
  plan.value = { ...plan.value, actors: remaining.map((a, i) => ({ ...a, id: 'npc-' + (i + 1) })) }
  index.value = Math.min(index.value, remaining.length - 1)
}
</script>

<template>
  <section class="traffic" data-testid="traffic-editor" aria-label="同场交通配置">
    <header>
      <label class="toggle"><input type="checkbox" aria-label="启用同场交通" :checked="!!plan" :disabled="!!blocked && !plan" @change="toggle" />
        <strong>启用同场交通</strong></label>
      <span>{{ plan ? '任务草稿 · 尚未生效' : '默认关闭 · 只读模板预览' }}</span>
    </header>
    <p v-if="blocked" role="alert">{{ blocked }}
      <button v-if="!sceneBound && !fleet" type="button" @click="emit('scene')">选择原生场景 →</button>
    </p>
    <nav aria-label="交通场景模板">
      <button v-for="(name, key) in trafficTemplates" :key="key" type="button" :aria-pressed="!plan && preview === key"
        :disabled="!!plan && !editable" @click="choose(key)">{{ name }}</button>
    </nav>
    <small>{{ plan ? '选择模板会重置当前交通草稿。' : '选择模板查看初始参数，勾选后可编辑。' }}仅供隔离仿真。
      <template v-if="fleet">以 V1 为基准，额外参与者不计入四辆 VUT。</template>
    </small>
    <div class="scale" aria-label="参与者计划距离示意">
      <span>{{ fleet ? 'V1' : '自车' }}</span>
      <span v-for="a in actors" :key="a.id" class="marker" :style="{ left: Math.max(8, Math.min(100, a.distanceM || 0)) + '%' }">
        {{ a.id }}<br>{{ Number.isFinite(a.distanceM) ? a.distanceM : '—' }} m
      </span>
    </div>
    <small>沿道路的计划距离示意，实际位置以原生帧为准。</small>
    <div class="actors">
      <button v-for="(a, i) in actors" :key="a.id" type="button" :aria-pressed="i === index" @click="index = i">
        {{ a.id }} · {{ trafficModels[a.category].name }}
      </button>
      <button v-if="editable" type="button" :disabled="actors.length >= 4 || !(nextDistance <= 100)" @click="add">添加参与者</button>
      <button v-if="editable" type="button" :disabled="actors.length === 1" @click="remove">移除所选</button>
    </div>
    <fieldset :disabled="!editable">
      <legend>{{ current.id }} · {{ current.blueprint }}</legend>
      <label>类别<select aria-label="参与者类别" :value="current.category" @change="setCategory(($event.target as HTMLSelectElement).value as TrafficCategory)">
        <option v-for="(model, key) in trafficModels" :key="key" :value="key">{{ model.name }}</option>
        <option disabled value="electric-two-wheeler">电动两轮车 · 无可用蓝图</option>
      </select></label>
      <label>行为<select aria-label="参与者行为" :value="current.behavior" @change="setBehavior(($event.target as HTMLSelectElement).value as TrafficBehavior)">
        <option v-for="(label, key) in trafficBehaviors" :key="key" :value="key"
          :disabled="(current.category === 'pedestrian') !== (key === 'cross')">{{ label }}</option>
      </select></label>
      <label>初始距离（8–100 m）<input aria-label="初始距离" type="number" min="8" max="100" step="any"
        :value="current.distanceM" @input="change({ distanceM: ($event.target as HTMLInputElement).valueAsNumber })" /></label>
      <label>目标速度（0.5–{{ speedLimit(current.category) }} m/s）<input aria-label="目标速度" type="number" min="0.5" :max="speedLimit(current.category)" step="any"
        :value="current.speedMps" @input="change({ speedMps: ($event.target as HTMLInputElement).valueAsNumber })" /></label>
      <label>触发步（1–1200）<input aria-label="交通触发步" type="number" min="1" max="1200" step="1"
        :value="current.triggerStep" :disabled="current.behavior === 'cruise'" @input="change({ triggerStep: ($event.target as HTMLInputElement).valueAsNumber })" /></label>
      <label>持续步数（1–1200）<input aria-label="交通持续步数" type="number" min="1" max="1200" step="1"
        :value="current.durationSteps" @input="change({ durationSteps: ($event.target as HTMLInputElement).valueAsNumber })" /></label>
      <label>触发概率（0–100%）<input aria-label="触发概率" type="number" min="0" max="100" step="1"
        :value="current.probabilityPct" :disabled="current.behavior === 'cruise'" @input="change({ probabilityPct: ($event.target as HTMLInputElement).valueAsNumber })" /></label>
      <label>交通随机种子（默认 42）<input aria-label="交通随机种子" type="number" min="0" max="4294967295" step="1"
        :value="display.seed" @input="plan && editable && (plan = { ...plan, seed: ($event.target as HTMLInputElement).valueAsNumber })" /></label>
    </fieldset>
    <small>最多 4 个，按距离递增，间隔至少 12 m。概率按种子和参与者编号抽样，预检后核对。移除后将重新编号。</small>
    <p v-if="current.behavior === 'cruise'">巡航从第 1 步开始，持续窗口结束后刹停。</p>
    <p v-if="actors.some(a => a.behavior === 'wrong-way')" role="alert">逆行仅允许在独占的隔离仿真环境中执行。</p>
  </section>
</template>

<style scoped>
.traffic { display: grid; gap: 9px; }
header, nav, .actors, .toggle { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
header { justify-content: space-between; }
.toggle { color: var(--aw-color-text-primary); cursor: pointer; }
input[type=checkbox] { width: 16px; height: 16px; accent-color: var(--aw-color-primary); }
fieldset { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(133px, 100%), 1fr)); gap: 10px; min-width: 0;
  padding: 10px; border: 1px solid var(--aw-color-border); border-radius: 5px; }
label { display: grid; gap: 3px; min-width: 0; font-size: 12px; }
input, select, button { min-width: 0; padding: 6px 8px; background: var(--aw-color-panel-secondary); color: var(--aw-color-text-primary);
  border: 1px solid var(--aw-color-border); border-radius: 4px; font: inherit; }
button { cursor: pointer; }
button:disabled { cursor: not-allowed; opacity: .55; }
button:enabled:hover, button[aria-pressed=true] { border-color: var(--aw-color-info); color: var(--aw-color-info); }
small, header span { color: var(--aw-color-text-secondary); font-size: 12px; }
p { margin: 0; }
[role=alert] { color: var(--aw-color-warning); }
.scale { margin: 0 26px; position: relative; border-top: 1px dashed var(--aw-color-border); height: 34px; font-size: 11px; }
.scale span { position: absolute; transform: translateX(-50%); white-space: nowrap; text-align: center; }
.scale span::before { content: ''; display: block; width: 6px; height: 6px; margin: -3px auto 0; border-radius: 50%; background: currentColor; }
.marker { color: var(--aw-color-info); }
@media (max-width: 590px) { .scale { display: flex; flex-wrap: wrap; gap: 10px; height: auto; margin: 0; border: 0; }
  .scale span { position: static; transform: none; } .scale span::before { display: none; } }
</style>
