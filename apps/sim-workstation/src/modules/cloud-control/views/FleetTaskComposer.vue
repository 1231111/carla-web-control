<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api } from '../api/index'
import { type ManagedResource } from '../../resource-library/contracts/index'
import DynamicsProfileSelect from '../../resource-library/views/DynamicsProfileSelect.vue'
import { perVehicleDynamicsBinding, type DynamicsBinding } from '../../resource-library/nativeMass'
import { ElDialog } from 'element-plus'
import { useCatalogue } from '../../../app/stores/catalogue'
import type { CapabilityRegistry } from '../../requirements/models/capabilityRegistry'
import { useFleetTask } from '../models/useFleetTask'
import TrafficPlanEditor from '../../dashboard/views/TrafficPlanEditor.vue'
import TrafficEvidence from '../../simulation/components/TrafficEvidence.vue'
import type { TrafficPlan } from '../../simulation/models/trafficPlan'
import {
  bounds, checkConfig, cloudVersion, conditions, evaluationId, expandUnifiedDynamicsBinding,
  injectionLabel, models, policyVersion, states, vehicles,
  type Blueprint, type Condition, type FleetDynamicsBinding, type Vut,
} from '../models/fleet'

const props = defineProps<{ registry?: CapabilityRegistry }>()
const catalogue = useCatalogue()
const { task, taskId, snapshot, run, world, uncertain, active, busy, error, reset, load, save, preflight, create, reconcile }
  = useFleetTask(() => props.registry?.sha256)
const availability = computed(() => props.registry?.modes.find(row => row.id === 'multi-vut'))
const allowed = computed(() => ['supported', 'partial'].includes(availability.value?.status ?? ''))
const visible = ref(false), preview = ref(false)
const trafficOpen = ref(false), traffic = ref<TrafficPlan | null>(null)
const trafficBlocked = computed(() => !allowed.value || !world.value?.ready || busy.value
  ? '只读预览。编辑前需确认隔离云控服务与独占空世界。' : '')
const blank = () => ({
  project: '', name: '', steps: 40, models: vehicles.map((): Blueprint => 'vehicle.tesla.model3'),
  condition: '' as Condition | '', target: 'V1' as Vut, step: 3, value: '' as number | '',
  dynamicsMode: 'unified' as 'unified' | 'per-vehicle',
  unifiedBinding: null as DynamicsBinding | null,
  perVehicleBindings: vehicles.map((): DynamicsBinding | null => null),
})
const resources = ref<ManagedResource[]>([])
const resourcesLoading = ref(false)
async function loadResources() {
  resourcesLoading.value = true
  try { resources.value = (await api.listResources('vehicle')).resources }
  catch { resources.value = [] } finally { resourcesLoading.value = false }
}
const dynamicsBindings = computed<FleetDynamicsBinding[] | null>(() => {
  if (draft.dynamicsMode === 'unified') {
    return draft.unifiedBinding ? expandUnifiedDynamicsBinding(draft.unifiedBinding) : null
  }
  return draft.perVehicleBindings.every(Boolean)
    ? vehicles.map((vutId, i) => ({ vutId, resourceVersion: draft.perVehicleBindings[i]! }))
    : null
})
const unifiedBlueprintMismatch = computed(() => draft.dynamicsMode === 'unified'
  && new Set(draft.models).size > 1)
const draft = reactive(blank())
watch(() => draft.condition, () => { draft.value = '' }, { flush: 'sync' })
const limit = computed(() => draft.condition ? bounds[draft.condition] : undefined)
const planned = computed(() => {
  try {
    if (!task.value && unifiedBlueprintMismatch.value) {
      throw new Error('统一动力学档案仅适用于四车车型一致时；当前车型不一致，请改用「每车绑定」为每辆车选对应蓝图的档案。')
    }
    const config = checkConfig(task.value?.executionConfig ?? {
      mode: 'multi-vut', executionTarget: 'carla-gateway',
      cloudControl: { cloudVersion, policyVersion, steps: draft.steps, blueprints: [...draft.models] },
      bsm: draft.condition ? { kind: draft.condition, vutId: draft.target, step: draft.step, value: limit.value ? draft.value : 0 } : null,
      dynamicsBinding: dynamicsBindings.value ? perVehicleDynamicsBinding(dynamicsBindings.value) : undefined,
      ...(traffic.value ? { trafficPlan: traffic.value } : {}),
    })
    return { config, issue: '' }
  } catch (cause) { return { issue: cause instanceof Error ? cause.message : String(cause) } }
})
const project = computed(() => catalogue.projects.items?.find(item => item.id === draft.project))
const ready = computed(() => !!(world.value?.ready && allowed.value && !busy.value && planned.value.config
  && draft.name.trim() && project.value))
function fillDefaults() {
  if (!draft.name.trim()) {
    const now = new Date()
    const pad = (n: number) => String(n).padStart(2, '0')
    draft.name = `多车云控测试 · ${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`
  }
  if (!draft.project && catalogue.projects.items?.length) draft.project = catalogue.projects.items[0].id
}
watch(() => catalogue.projects.items, () => { if (visible.value && !active.value) fillDefaults() })
function open(index?: number, id?: string) {
  visible.value = true
  if (busy.value || active.value) return
  reset()
  if (id) { traffic.value = null; Object.assign(draft, blank()) }
  trafficOpen.value = index === 1 || index === 8
  preview.value = !!id
  fillDefaults()
  void loadResources()
  if (allowed.value) void load(id)
}
function close() {
  if (!busy.value) visible.value = false
}
async function apply() {
  if (!ready.value || !planned.value.config || !world.value?.ready) return
  preview.value = true
  await save({ projectId: draft.project, name: draft.name.trim(), scenarioVersionId: world.value.scenarioVersionId,
    executionConfig: planned.value.config })
  if (task.value) {
    void catalogue.tasks.load()
    await preflight()
  }
}
defineExpose({ open, restoreTask: (id: string, _hash: string) => open(undefined, id),
  locked: computed(() => active.value || busy.value), summary: computed(() => uncertain.value ? '待核对写入结果'
    : run.value ? '查看四车 Run' : task.value ? '四车任务预检' : '') })
</script>

<template>
  <ElDialog :model-value="visible" title="多车云控在环 · 隔离软件测试" width="min(720px, 94vw)" top="6vh"
    append-to-body destroy-on-close :show-close="!busy" :close-on-click-modal="false" :close-on-press-escape="!busy"
    @update:model-value="!$event && close()">
    <section class="fleet-composer" data-testid="fleet-task">
      <p v-if="!allowed" role="alert">{{ availability?.reason || '能力注册表不可用，已禁止写入' }}</p>
      <p v-else-if="!world?.ready">创建前须通过云控自检，并确认独占的仿真引擎空世界。</p>
      <template v-if="!preview && !active">
        <button type="button" :aria-expanded="trafficOpen" @click="trafficOpen = !trafficOpen">
          同场交通模板 · {{ traffic ? traffic.actors.length + ' 个参与者' : '默认关闭' }} {{ trafficOpen ? '收起' : '展开' }}
        </button>
        <TrafficPlanEditor v-show="trafficOpen" v-model="traffic" :blocked="trafficBlocked" :scene-bound="!!world?.ready" fleet />
        <p v-if="traffic && traffic.actors.some(a => a.triggerStep + a.durationSteps - 1 > draft.steps)" role="alert">
          部分计划窗口超出闭环步数，本次运行无法覆盖相应窗口。
        </p>
      </template>
      <template v-if="world?.ready">
        <p>隔离环境 · {{ world.map.nativeName }} · 世界 {{ world.worldId }} · 原生场景 {{ world.scenarioVersionId }}</p>
        <details><summary>服务版本与地图摘要</summary>
          <p>网关 {{ world.gatewayId }} · OpenDRIVE SHA-256 {{ world.map.opendriveSha256 }}</p>
          <p>云控 {{ world.cloudVersion }} · 策略 {{ world.policyVersion }} · 固定评价 {{ evaluationId }}</p>
        </details>
        <p>四辆 VUT 由仿真运行时统一创建和回收。每辆车必须冻结绑定动力学档案（统一档案展开为四份，或每车各一份）；传感器与环境沿用原生配置，不绑定单车算法。</p>
      </template>
      <fieldset v-if="world?.ready && !preview && !active" :disabled="busy">
        <legend>协同调度 · 四车同场</legend>
        <div class="fields">
          <label>任务名称<input v-model="draft.name" aria-label="任务名称" maxlength="120" /></label>
          <label>所属项目<select v-model="draft.project" aria-label="所属项目"><option value="">选择项目</option>
            <option v-for="item in catalogue.projects.items" :key="item.id" :value="item.id">{{ item.name }}</option>
          </select></label>
          <label v-for="(vut, i) in vehicles" :key="vut">{{ vut }} 车型
            <select v-model="draft.models[i]" :aria-label="vut + ' 车型'">
              <option v-for="(name, model) in models" :key="model" :value="model">{{ name }}</option>
            </select>
          </label>
          <label>闭环步数（12–240，默认 40）
            <input v-model.number="draft.steps" type="number" aria-label="闭环步数" min="12" max="240" step="1" />
          </label>
          <fieldset class="dynamics-mode">
            <legend>动力学档案绑定（正式任务必须绑定）</legend>
            <label><input v-model="draft.dynamicsMode" type="radio" value="unified" aria-label="统一动力学档案" />
              统一档案：四车共用同一冻结版本（保存时展开为 V1–V4 四份相同绑定；四车车型须一致）</label>
            <label><input v-model="draft.dynamicsMode" type="radio" value="per-vehicle" aria-label="每车动力学档案" />
              每车绑定：V1–V4 各选一份档案版本（可不同车型/历史版复现）</label>
            <DynamicsProfileSelect v-if="draft.dynamicsMode === 'unified'" :resources="resources"
              :model-value="draft.unifiedBinding" label="统一动力学档案" :loading="resourcesLoading"
              :blueprint-id="draft.models[0]"
              @update:model-value="draft.unifiedBinding = $event" />
            <template v-else>
              <DynamicsProfileSelect v-for="(vut, i) in vehicles" :key="vut" :resources="resources"
                :model-value="draft.perVehicleBindings[i]" :label="vut + ' 动力学档案'"
                :loading="resourcesLoading" :blueprint-id="draft.models[i]"
                @update:model-value="draft.perVehicleBindings[i] = $event" />
            </template>
            <p v-if="unifiedBlueprintMismatch" role="alert">统一动力学档案仅适用于四车车型一致时；当前车型不一致，请改用「每车绑定」。</p>
          </fieldset>
          <label>BSM 测试工况<select v-model="draft.condition" aria-label="BSM 测试工况">
            <option value="">正常运行，无注入（默认）</option>
            <option v-for="(name, key) in conditions" :key="key" :value="key">{{ name }}</option>
          </select></label>
          <template v-if="draft.condition">
            <label>目标车辆<select v-model="draft.target" aria-label="目标车辆">
              <option v-for="v in vehicles" :key="v">{{ v }}</option>
            </select></label>
            <label>注入步（3–{{ draft.steps - 3 }}）
              <input v-model.number="draft.step" type="number" aria-label="注入步" min="3" :max="draft.steps - 3" step="1" />
            </label>
            <label v-if="limit">{{ conditions[draft.condition] }}（{{ limit.unit }}，{{ limit.min }} 至 {{ limit.max }}）
              <input v-model.number="draft.value" type="number" aria-label="注入值" :min="limit.min" :max="limit.max"
                :step="limit.integer ? 1 : 'any'" placeholder="填写精确值" />
            </label>
          </template>
        </div>
        <p v-if="draft.condition">合成异常仅通过隔离云控接口注入，不直接写入车辆状态。</p>
        <p v-if="planned.issue || catalogue.projects.error" role="alert">{{ planned.issue || catalogue.projects.error }}</p>
      </fieldset>
      <template v-else-if="preview && planned.config">
        <h3>{{ task?.name || draft.name }} · {{ task?.projectId || project?.name }}</h3>
        <p>{{ planned.config.cloudControl.steps }} 步 · {{ injectionLabel(planned.config.bsm) }}</p>
        <TrafficEvidence :plan="planned.config.trafficPlan" fleet />
        <p v-for="(model, i) in planned.config.cloudControl.blueprints" :key="i">{{ vehicles[i] }} · {{ models[model] }}
          · 动力学档案冻结 v{{ planned.config.dynamicsBinding.vehicles[i]?.resourceVersion }}</p>
        <p v-if="!active">保存仅新建任务并自动只读预检，Run 绑定需单独确认。</p>
      </template>
      <p v-if="task">已回读任务确认</p>
      <details v-if="task"><summary>详情</summary><p>任务编号 {{ task.id }}</p></details>
      <p v-if="snapshot">预检快照已核对</p>
      <details v-if="snapshot"><summary>详情</summary><p>快照摘要 {{ snapshot.sha256 }}</p></details>
      <p v-if="run">已回读 Run 记录确认 · {{ states[run.state] }}</p>
      <details v-if="run"><summary>详情</summary><p>运行编号 {{ run.id }}</p></details>
      <p v-if="busy" role="status">正在核对服务响应…</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="uncertain && !busy" role="alert">写入结果未知，禁止重复提交。请只读核对。</p>
      <nav v-if="!busy">
        <RouterLink :to="{ path: '/tasks', query: { select: taskId || undefined } }" @click="close">测试任务</RouterLink>
        <RouterLink :to="{ path: '/cloud-control', query: { runId: run?.id } }" @click="close">{{ run ? '打开四车运行控制 →' : '查看云控服务 →' }}</RouterLink>
      </nav>
    </section>
    <template #footer>
      <div class="actions">
        <button type="button" :disabled="busy" @click="close">{{ active ? '关闭' : '取消' }}</button>
        <button v-if="uncertain" type="button" :disabled="busy || (!taskId && uncertain === 'task')" @click="reconcile">只读核对</button>
        <template v-else-if="allowed">
          <button v-if="active" type="button" :disabled="busy" @click="reset(); close()">另建任务</button>
          <button v-if="!run && (!world?.ready || error)" type="button" :disabled="busy" @click="load(taskId || undefined)">重读隔离环境</button>
          <template v-if="task && !run">
            <button v-if="!snapshot" class="primary" type="button" :disabled="busy || !world?.ready" @click="preflight">只读预检</button>
            <button v-else class="primary" type="button" :disabled="busy" @click="create">创建绑定 Run</button>
          </template>
          <template v-else-if="preview && !active && !taskId">
            <button type="button" :disabled="busy" @click="preview = false">返回编辑</button>
            <button class="primary" type="button" :disabled="!ready" @click="apply">应用到新任务</button>
          </template>
          <template v-else-if="!active && !taskId">
            <button type="button" :disabled="!ready" @click="preview = true">预览草稿</button>
            <button class="primary" type="button" :disabled="!ready" @click="apply">应用到新任务</button>
          </template>
        </template>
      </div>
    </template>
  </ElDialog>
</template>

<style scoped>
.fleet-composer { font-size: 13px; line-height: 1.6; max-height: 66vh; overflow: auto; overflow-wrap: anywhere; }
.dynamics-mode { display: grid; gap: 8px; grid-column: 1 / -1; }
.fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(260px,100%),1fr)); gap: 12px; }
fieldset { border: 1px solid var(--aw-color-border); min-width: 0; padding: 14px; border-radius: 6px; }
label { display: grid; gap: 5px; min-width: 0; }
button, select, input { font: inherit; color: var(--aw-color-text-primary); min-width: 0; padding: 7px 10px;
  background: var(--aw-color-panel-secondary); border: 1px solid var(--aw-color-border); border-radius: 5px; }
p { margin: 8px 0; }
button, summary { cursor: pointer; }
button:disabled { opacity: .55; cursor: not-allowed; }
button:enabled:hover, .primary, a { color: var(--aw-color-primary); border-color: var(--aw-color-primary); }
.actions, nav { display: flex; gap: 10px; flex-wrap: wrap; justify-content: flex-end; }
[role=alert] { color: var(--aw-color-warning); }
</style>
