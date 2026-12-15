<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, shallowRef, watch } from 'vue'
import { ElDialog } from 'element-plus'
import { api, type EvaluationRule, type ManagedResource, type ResourceType } from '../../../api'
import { getNavItem } from '../../../app/layout/nav'
import { useCatalogue } from '../../../app/stores/catalogue'
import { type CapabilityRegistry, type ExecutionMode } from '../../requirements/models/capabilityRegistry'
import { resourceCapabilitySummary } from '../../resource-library/stores/resourceLibrary'
import type { ScenarioVersion } from '../../simulation/models/scene'
import { testModes, type TaskSelection } from '../models/benchTask'
import { parameters, sceneInfo } from '../models/benchParameters'
import { useBenchTransaction } from '../models/useBenchTransaction'

const props = defineProps<{
  mode: ExecutionMode
  registry?: CapabilityRegistry
  cards: { title: string; message: string; value: string; to: string }[]
}>()
const catalogue = useCatalogue()
const { task, taskId, run, active, checked, error, busy, uncertain, reset, persist, restore, preflight, create, reconcile } = useBenchTransaction()
const visible = ref(false)
const restoring = ref(false)
const tab = ref(0)
const preview = ref(false)
const current = computed(() => props.cards[tab.value] ?? props.cards[0])
const status = computed(() => props.registry?.modes.find(item => item.id === props.mode))
const allowed = computed(() => props.mode === 'single-ai' && ['partial', 'supported'].includes(status.value?.status ?? ''))
const blank = () => ({ name: '', project: '', scene: '', version: '', algorithm: '', rule: '', vehicle: '', sensor: '', environment: '' })
const draft = reactive(blank())
const versions = shallowRef<ScenarioVersion[]>([])
const rules = shallowRef<EvaluationRule[]>([])
const resources = shallowRef<ManagedResource[]>([])
const loading = ref(false), reading = ref(false), loadError = ref(''), versionError = ref('')
let lists: AbortController | undefined, scenes: AbortController | undefined
function release() { lists?.abort(); scenes?.abort() }
onBeforeUnmount(release)

async function refresh() {
  release()
  const owned = lists = new AbortController()
  loading.value = true
  resources.value = []
  rules.value = []
  loadError.value = ''
  try {
    const [assets, evaluations] = await Promise.all([api.listResources(undefined, owned.signal), api.listEvaluationRules(owned.signal)])
    if (owned.signal.aborted) return
    if (!Array.isArray(assets.resources) || !Array.isArray(evaluations.evaluationRules)) throw new Error('资源或评价规则目录格式异常')
    resources.value = assets.resources
    rules.value = evaluations.evaluationRules
  } catch (e) {
    if (!owned.signal.aborted) loadError.value = e instanceof Error ? e.message : String(e)
  } finally { if (!owned.signal.aborted) loading.value = false }
}
watch(() => draft.scene, async id => {
  scenes?.abort()
  versions.value = []
  draft.version = versionError.value = ''
  reading.value = !!id
  if (!id) return
  const owned = scenes = new AbortController()
  try {
    const result = await api.listScenarioVersions(id, owned.signal)
    if (!owned.signal.aborted) versions.value = result.versions.filter(row => row.scenarioId === id && row.validationStatus === 'valid')
  } catch (e) {
    if (!owned.signal.aborted) versionError.value = e instanceof Error ? e.message : String(e)
  } finally { if (!owned.signal.aborted) reading.value = false }
}, { flush: 'sync' })

function open(index = 1) {
  tab.value = index
  visible.value = true
  if (!active.value) {
    reset()
    restoring.value = false
    preview.value = false
    Object.assign(draft, blank())
    void refresh()
  }
}
async function restoreTask(id: string, hash: string) {
  if (busy.value || active.value || visible.value) return
  restoring.value = visible.value = true
  preview.value = true
  await restore(id, hash)
}
function close() {
  if (busy.value) return
  release()
  if (!active.value) Object.assign(draft, blank())
  visible.value = false
}
const summary = computed(() => uncertain.value ? '待核对写入结果' : run.value ? '查看 Run' : task.value ? '任务预检' : '')
defineExpose({ open, restoreTask, summary, locked: computed(() => active.value || busy.value) })

const slots: Record<string, ResourceType | undefined> = { vehicles: 'vehicle', sensors: 'sensor', environments: 'environment' }
const kind = computed(() => slots[current.value.to])
const assetFor = (type: ResourceType) => resources.value.find(row => row.type === type && row.id === draft[type])
const asset = computed(() => kind.value ? assetFor(kind.value) : undefined)
const project = computed(() => catalogue.projects.items?.find(row => row.id === draft.project))
const scenario = computed(() => catalogue.scenarios.items?.find(row => row.id === draft.scene))
const version = computed(() => versions.value.find(row => row.id === draft.version))
const info = computed(() => sceneInfo(version.value))
const algorithm = computed(() => catalogue.algorithms.items?.find(row => row.id + '@' + row.detail === draft.algorithm))
const rule = computed(() => rules.value.find(row => row.id === draft.rule))
const params = computed(() => parameters(version.value, current.value.to, asset.value))
const extra = computed(() => resources.value.filter(row => draft[row.type] === row.id))
const source = computed(() => asset.value ? '资源库 · ' + asset.value.name + ' v' + asset.value.version
  : version.value ? (info.value.native ? 'CARLA 原生采集' : '场景编辑器') + ' · ' + version.value.version : '尚未选择场景版本')
const warning = computed(() => {
  if (!version.value) return ''
  if (!info.value.native) return '当前仅可执行已采集的 CARLA 原生场景版本，编辑场景仅可保存为测试计划。'
  if (!info.value.digest) return '当前原生场景缺少 OpenDRIVE 摘要，请更新网关并重新采集。'
  if (extra.value.length) return '外加资源版本仅可保存，当前网关无法应用和回读，禁止创建 Run。'
  return ''
})
const rows = computed(() => props.cards.map(card => {
  const type = slots[card.to]
  const chosen = type && assetFor(type)
  const label = type ? chosen ? chosen.name + ' · v' + chosen.version : '沿用场景版本'
    : card.to === 'scenarios' ? scenario.value && version.value && scenario.value.name + ' · ' + version.value.version
    : card.to === 'algorithms' ? algorithm.value && algorithm.value.name + ' · ' + algorithm.value.detail
    : card.to === 'evaluation-rules' ? rule.value && rule.value.version + ' · ' + rule.value.metrics.length + ' 项指标'
    : '服务和策略版本未绑定'
  return { title: card.title, label: label || '待选择' }
}))
const restoredRows = computed(() => {
  const row = task.value
  if (!row) return []
  const refs = row.executionConfig.resourceVersions as { id: string; version: number; type: string }[]
  return [
    ['项目', row.projectId], ['场景版本', row.scenarioVersionId], ['算法版本', row.algorithmVersionId],
    ['评价目标', String(row.evaluationConfig.ruleId) + ' · ' + row.evaluationConfig.ruleVersion],
    ['附加资源', refs.map(item => item.type + ' · ' + item.id + ' v' + item.version).join('、') || '沿用场景快照'],
  ]
})
const ready = computed(() => allowed.value && draft.name.trim() && project.value && scenario.value && version.value
  && algorithm.value && rule.value && !loading.value && !reading.value && !loadError.value && !versionError.value
  && (['vehicle', 'sensor', 'environment'] as const).every(type => !draft[type] || !!assetFor(type)))
async function apply() {
  if (!preview.value || busy.value || !ready.value || !rule.value || !props.registry) return
  const selection: TaskSelection = {
    scenarioId: draft.scene, registryHash: props.registry.sha256,
    input: { name: draft.name.trim(), projectId: draft.project, scenarioVersionId: draft.version, algorithmVersionId: draft.algorithm,
      executionConfig: { executionTarget: 'carla-gateway', mode: props.mode,
        resourceVersions: extra.value.map(({ id, version, type }) => ({ id, version, type })) },
      evaluationConfig: { ruleId: rule.value.id, ruleVersion: rule.value.version } },
  }
  await persist(selection)
  if (task.value) void catalogue.tasks.load()
}
</script>

<template>
  <ElDialog :model-value="visible" :title="testModes[mode] + ' · ' + (active ? '任务核对' : preview ? '草稿预览' : current.title + '配置')"
    width="min(740px, 94vw)" top="7vh" append-to-body destroy-on-close :show-close="!busy"
    :close-on-click-modal="false" :close-on-press-escape="!busy" @update:model-value="!$event && close()">
    <div class="composer" data-testid="bench-task">
      <p v-if="!allowed" role="alert">{{ status?.reason || '能力注册表不可用，无法保存或执行。' }}
        <template v-if="mode === 'hil'">硬件未接入，只能标记软件在环。</template></p>
      <p v-else class="muted">{{ status?.reason }} · {{ registry?.version }}</p>
      <template v-if="!preview && !active">
        <div class="pair">
          <label>任务名称<input v-model="draft.name" aria-label="任务名称" placeholder="输入本次测试名称" /></label>
          <label>所属项目<select v-model="draft.project" aria-label="所属项目"><option value="">选择项目</option>
            <option v-for="item in catalogue.projects.items" :key="item.id" :value="item.id">{{ item.name }} · {{ item.detail }}</option>
          </select></label>
        </div>
        <nav><button v-for="(card, index) in cards" :key="card.title" type="button" :aria-pressed="index === tab" @click="tab = index">{{ card.title }}</button></nav>
        <div class="editor">
          <div v-if="current.to === 'scenarios'" class="pair">
            <label>场景<select v-model="draft.scene" aria-label="场景"><option value="">选择场景</option>
              <option v-for="item in catalogue.scenarios.items" :key="item.id" :value="item.id">{{ item.name }} · {{ item.detail }}</option>
            </select></label>
            <label>已校验版本<select v-model="draft.version" aria-label="已校验版本" :disabled="!versions.length">
              <option value="">{{ reading ? '读取中…' : draft.scene && !versions.length ? '无有效版本' : '选择版本' }}</option>
              <option v-for="item in versions" :key="item.id" :value="item.id">{{ item.version }} · {{ item.mapId }}</option>
            </select></label>
          </div>
          <template v-else-if="current.to === 'algorithms'">
            <label>注册版本<select v-model="draft.algorithm" aria-label="算法版本"><option value="">选择算法模型</option>
              <option v-for="item in catalogue.algorithms.items" :key="item.id" :value="item.id + '@' + item.detail">{{ item.name }} · {{ item.detail }}</option>
            </select></label>
          </template>
          <template v-else-if="current.to === 'evaluation-rules'">
            <label>测评规则<select v-model="draft.rule" aria-label="测评规则"><option value="">选择规则版本</option>
              <option v-for="item in rules" :key="item.id" :value="item.id">{{ item.version }} · {{ item.note || item.id }}</option>
            </select></label>
            <p v-if="rule">{{ rule.metrics.length }} 项指标 · 必需 {{ rule.required.join('、') || '无' }}</p>
          </template>
          <template v-else-if="kind">
            <label>{{ current.title }}来源<select v-model="draft[kind]" :aria-label="current.title + '来源'">
              <option value="">默认沿用场景快照</option>
              <option v-for="item in resources.filter(row => row.type === kind)" :key="item.id" :value="item.id">
                {{ item.name }} · v{{ item.version }} · 仅计划
              </option>
            </select></label>
            <p>{{ source }} · 未写入引擎<span v-if="kind === 'vehicle'"> · 车辆和动力学共用资源版本，未标定</span></p>
            <p v-if="asset">{{ resourceCapabilitySummary(asset) }} · {{ asset.status }}</p>
            <p v-else-if="kind === 'vehicle' && version">车型 {{ info.ego.typeId || info.ego.model || '未提供' }}</p>
            <table v-if="params.length">
              <thead><tr><th>参数</th><th>版本值</th><th>单位</th><th>范围</th><th>默认值</th></tr></thead>
              <tbody><tr v-for="(row, index) in params" :key="index"><td>{{ row.label }}</td><td>{{ row.value }}</td>
                <td>{{ row.unit }}</td><td>{{ row.range }}</td><td>{{ row.fallback }}</td></tr></tbody>
            </table>
            <p v-if="kind === 'environment'" class="muted">路面附着设定尚未取得物理回读。</p>
          </template>
          <p class="muted">{{ current.value }} · {{ current.message }}</p>
          <nav>
            <RouterLink :to="'/' + current.to" @click="close">打开{{ getNavItem(current.to).title }} →</RouterLink>
            <RouterLink v-if="current.to === 'scenarios'" to="/scenario-editor" @click="close">打开场景编辑器 →</RouterLink>
            <RouterLink v-if="current.to === 'scenarios'" to="/sim-workstation?panel=control" @click="close">采集原生场景 →</RouterLink>
            <RouterLink v-if="current.to === 'algorithms'" to="/tasks" @click="close">配置测试任务 →</RouterLink>
            <RouterLink v-if="current.to === 'sensors'" to="/?panel=monitor" @click="close">查看运行监控 →</RouterLink>
            <RouterLink v-if="current.to === 'evaluation-rules'" to="/metrics" @click="close">管理指标定义 →</RouterLink>
          </nav>
        </div>
        <p v-if="loading" role="status">正在读取资源和评价规则…</p>
        <p v-if="loadError || versionError || catalogue.projects.error || catalogue.scenarios.error || catalogue.algorithms.error" role="alert">
          {{ loadError || versionError || catalogue.projects.error || catalogue.scenarios.error || catalogue.algorithms.error }}
        </p>
      </template>
      <template v-else>
        <template v-if="restoring">
          <strong>{{ task?.name || (busy ? '正在读取已保存任务…' : '无法还原任务') }}</strong>
          <dl v-if="task"><template v-for="[title, label] in restoredRows" :key="title"><dt>{{ title }}</dt><dd>{{ label }}</dd></template></dl>
        </template>
        <template v-else>
          <strong>{{ project?.name || draft.project }} / {{ draft.name }}</strong>
          <dl><template v-for="row in rows" :key="row.title"><dt>{{ row.title }}</dt><dd>{{ row.label }}</dd></template></dl>
          <p v-if="!active">应用将新建测试任务草稿，冻结所选版本。不会启动仿真或更改当前世界。</p>
        </template>
        <p v-if="task">已回读任务 {{ task.id }} · 尚未向引擎写入</p>
        <p v-if="checked">配置快照 SHA-256 · {{ checked.sha256 }}</p>
        <p v-if="run">已回读 Run {{ run.id }} · 尚未初始化和启动</p>
        <p v-else-if="checked && !uncertain">只读预检已核对版本。算法执行尚未验证，创建 Run 后请进入运行控制。</p>
        <p v-if="uncertain && !busy" role="alert">写入结果待核对，已禁止再次提交。</p>
        <nav v-if="active && !busy">
          <RouterLink :to="{ path: '/tasks', query: { select: taskId || undefined } }" @click="close">查看测试任务 →</RouterLink>
          <RouterLink v-if="run || warning || uncertain === 'run'" to="/sim-workstation?panel=control" @click="close">打开运行控制 →</RouterLink>
        </nav>
      </template>
      <p v-if="warning" role="alert">{{ warning }}</p>
      <p v-if="error" role="alert">{{ error }}</p>
    </div>
    <template #footer>
      <div class="actions">
        <button type="button" :disabled="busy" @click="close">{{ active ? '关闭' : '取消' }}</button>
        <button v-if="uncertain" type="button" :disabled="busy || (uncertain === 'task' && !taskId)" @click="reconcile">只读核对</button>
        <template v-else-if="active">
          <button type="button" :disabled="busy" @click="reset(); close()">另建任务</button>
          <button v-if="!run && !checked" type="button" class="confirm" :disabled="busy || !allowed" @click="preflight">只读预检</button>
          <button v-else-if="!run" type="button" class="confirm" :disabled="busy || !allowed || !!warning" @click="create">创建绑定 Run</button>
        </template>
        <template v-else-if="preview && !restoring">
          <button type="button" :disabled="busy" @click="preview = false">返回编辑</button>
          <button type="button" class="confirm" :disabled="busy || !ready" @click="apply">应用到新任务</button>
        </template>
        <button v-else-if="!restoring" type="button" class="confirm" :disabled="busy || !ready" @click="preview = true">预览草稿</button>
      </div>
    </template>
  </ElDialog>
</template>

<style scoped>
.composer { max-height: 62vh; overflow: auto; overflow-wrap: anywhere; font-size: 13px; line-height: 1.6; color: var(--aw-color-text-primary); }
.pair { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: 10px; }
.editor, dl { padding: 14px; border: 1px solid var(--aw-color-border); background: var(--aw-color-panel); border-radius: 7px; }
label { display: grid; gap: 4px; min-width: 0; }
input, select, button { padding: 7px 10px; border: 1px solid var(--aw-color-border); border-radius: 5px; font: inherit;
  color: var(--aw-color-text-primary); background: var(--aw-color-panel-secondary); min-width: 0; }
button { cursor: pointer; }
button:disabled { cursor: not-allowed; opacity: 0.5; }
nav, .actions { display: flex; gap: 6px; flex-wrap: wrap; }
nav { margin: 12px 0; }
.actions { justify-content: flex-end; font-size: 13px; }
button[aria-pressed=true], button:enabled:hover, .confirm { border-color: var(--aw-color-primary); color: var(--aw-color-primary); }
a { color: var(--aw-color-primary); margin-right: 10px; }
p { margin: 8px 0; }
p[role=alert] { color: var(--aw-color-warning); }
.muted, dt { color: var(--aw-color-text-secondary); }
dl { display: grid; grid-template-columns: auto 1fr; gap: 6px; }
table { width: 100%; border-collapse: collapse; font-size: 12px; }
th, td { text-align: left; padding: 6px; border-bottom: 1px solid var(--aw-color-border); }
</style>
