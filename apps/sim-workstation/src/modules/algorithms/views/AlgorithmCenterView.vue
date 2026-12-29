<!-- 算法中心：以用户任务为中心。先找算法、试运行、绑定任务；
  类型只是筛选与注册时的契约选择，不在顶部堆说明卡片。
  状态如实：控制类已跑通，云控隔离部署部分满足，其余未接入不可注册。 -->
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useRecordSelection } from '../../../app/layout/useRecordSelection'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import {
  AwButton, AwDialog, AwDrawer, AwInput, AwSelect, AwStatusTag, toast,
} from '../../../shared/components'
import {
  useAlgorithmsStore, algorithmHealthLabel, algorithmProtocolLabel, validateContractShape,
} from '../stores/algorithms'
import type { Algorithm, AlgorithmProtocol, AlgorithmType } from '../contracts/index'

interface TypeMeta {
  key: string
  label: string
  backendType: AlgorithmType | null
  input: string
  output: string
  metric: string
  state: 'on' | 'mid' | 'off'
  stateLabel: string
  registrable: boolean
  disabledReason?: string
}

const TYPES: TypeMeta[] = [
  { key: 'perception', label: '感知', backendType: 'perception',
    input: '相机图像 · 激光点云 · 雷达目标', output: '目标列表：位置 / 速度 / 类别 / 置信度',
    metric: '检出率 · 误检 · 距离精度', state: 'off', stateLabel: '未接入', registrable: false,
    disabledReason: '感知契约执行链未接入，暂不能注册，避免注册后跑不了' },
  { key: 'localization', label: '定位', backendType: null,
    input: '卫星 · 惯导 · 轮速', output: '车辆位姿',
    metric: '定位误差 · 漂移', state: 'off', stateLabel: '未接入', registrable: false,
    disabledReason: '定位契约执行链未接入，暂不能注册' },
  { key: 'planning', label: '决策规划', backendType: 'planning',
    input: '目标列表 · 地图 · 车辆状态', output: '轨迹或行为意图：跟车 / 换道 / 停车',
    metric: '安全性 · 舒适性', state: 'off', stateLabel: '未接入', registrable: false,
    disabledReason: '决策规划契约执行链未接入，暂不能注册' },
  { key: 'control', label: '控制', backendType: 'control',
    input: '目标轨迹 / 速度 · 车辆状态 · 传感器摘要', output: '油门 / 刹车 / 方向',
    metric: '跟踪精度 · 响应延迟', state: 'on', stateLabel: '已跑通', registrable: true },
  { key: 'end_to_end', label: '端到端', backendType: 'end_to_end',
    input: '传感器原始数据', output: '油门 / 刹车 / 方向或轨迹',
    metric: '整体驾驶表现', state: 'off', stateLabel: '未接入', registrable: false,
    disabledReason: '端到端契约执行链未接入，暂不能注册' },
  { key: 'cloud', label: '云控调度', backendType: null,
    input: '四车车况报文', output: '调度指令：顺序 / 速度 / 间距',
    metric: '调度安全 · 异常识别', state: 'mid', stateLabel: '隔离部署部分满足', registrable: false,
    disabledReason: '云控在「云控调度」页隔离部署运行，不在此注册' },
]

const CONTRACT_TEMPLATES: Record<string, string> = {
  control: JSON.stringify({
    input: { frame: { type: 'integer' }, simulationTime: { type: 'number' },
      vehicle: { type: 'object' }, sensors: { type: 'object' } },
    output: { throttle: { type: 'number' }, brake: { type: 'number' }, steer: { type: 'number' } },
  }, null, 2),
}

const store = useAlgorithmsStore()
const router = useRouter()
const filter = ref('all')
const keyword = ref('')
const detail = ref<Algorithm | null>(null)
const { notice, loaded, selectRow } = useRecordSelection({
  path: '/algorithms', label: '算法模型', records: () => store.items, reload: refresh,
  select(id) {
    store.select(id)
    detail.value = id ? store.items.find(item => item.id === id) ?? null : null
  },
})

const typeOf = (a: Algorithm): TypeMeta =>
  TYPES.find((t) => t.backendType === a.type) ?? TYPES[3]
const countOf = (key: string): number =>
  key === 'all' ? store.items.length
    : store.items.filter((a) => typeOf(a).key === key).length

const visible = computed(() => store.items.filter((a) =>
  (filter.value === 'all' || typeOf(a).key === filter.value) &&
  (!keyword.value.trim() || a.name.includes(keyword.value.trim()))))

function healthStatus(health: string): 'success' | 'danger' | 'info' | 'warning' {
  if (health === 'contract_valid') return 'success'
  if (health === 'failed') return 'danger'
  if (health === 'not_connected') return 'info'
  return 'warning'
}

async function refresh(): Promise<void> {
  try { await store.load(); loaded() }
  catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
}

/* ---------- 注册 / 编辑弹窗：先选类型，契约说明随选择动态展示 ---------- */
const dialogOpen = ref(false)
const editing = ref<Algorithm | null>(null)
const formTypeKey = ref('control')
const formName = ref('')
const formProtocol = ref<AlgorithmProtocol>('process')
const formContract = ref(CONTRACT_TEMPLATES.control)
const formParams = ref('')
const saving = ref(false)
const formType = computed(() => TYPES.find((t) => t.key === formTypeKey.value) ?? TYPES[3])

function pickType(t: TypeMeta): void {
  if (!t.registrable && !editing.value) return
  formTypeKey.value = t.key
  if (CONTRACT_TEMPLATES[t.key]) formContract.value = CONTRACT_TEMPLATES[t.key]
}
function openCreate(): void {
  editing.value = null
  formTypeKey.value = filter.value !== 'all' &&
    TYPES.find((t) => t.key === filter.value)?.registrable ? filter.value : 'control'
  formName.value = ''
  formProtocol.value = 'process'
  formContract.value = CONTRACT_TEMPLATES[formTypeKey.value] ?? CONTRACT_TEMPLATES.control
  formParams.value = JSON.stringify(
    { runtime: 'aw-hil.algorithm-process/1', package: 'example_algorithm' }, null, 2)
  dialogOpen.value = true
}
function openEdit(a: Algorithm): void {
  editing.value = a
  formTypeKey.value = typeOf(a).key
  formName.value = a.name
  formProtocol.value = a.protocol
  formContract.value = JSON.stringify(a.contract, null, 2)
  formParams.value = JSON.stringify(a.params ?? {}, null, 2)
  dialogOpen.value = true
}
function parseJson(text: string, label: string, required: boolean): Record<string, unknown> | null {
  const trimmed = text.trim()
  if (!trimmed) {
    if (required) toast.error(`${label}：不能为空`)
    return required ? null : {}
  }
  try {
    const parsed = JSON.parse(trimmed) as unknown
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      toast.error(`${label}：必须是 JSON 对象`)
      return null
    }
    return parsed as Record<string, unknown>
  } catch {
    toast.error(`${label}：JSON 解析失败`)
    return null
  }
}
async function save(): Promise<void> {
  const contract = parseJson(formContract.value, '契约', true)
  if (!contract) return
  const shapeError = validateContractShape(contract)
  if (shapeError) { toast.error(shapeError); return }
  const params = parseJson(formParams.value, '参数', false)
  if (!params) return
  const backendType = formType.value.backendType
  if (!backendType) { toast.error(formType.value.disabledReason ?? '该类型未接入'); return }
  saving.value = true
  try {
    if (editing.value) {
      await store.update(editing.value.id, {
        expectedVersion: editing.value.version, name: formName.value,
        type: backendType, protocol: formProtocol.value,
        contract: contract as Record<string, Record<string, unknown>>, params,
      })
      toast.success('算法已更新（类型/协议/契约变化时自动升版并重置健康为未验证）')
    } else {
      const created = await store.create({
        name: formName.value, type: backendType, protocol: formProtocol.value,
        contract: contract as Record<string, Record<string, unknown>>, params,
      })
      toast.success('算法已注册，可试运行验证')
      filter.value = formTypeKey.value
      openDetail(created)
    }
    dialogOpen.value = false
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    saving.value = false
  }
}

/* ---------- 行操作：试运行 / 绑定任务 / 详情 ---------- */
async function trialRun(a: Algorithm): Promise<void> {
  try {
    const updated = await store.healthCheck(a.id)
    toast.success(`试运行完成：${algorithmHealthLabel(updated.health)}`)
    if (detail.value?.id === a.id) detail.value = updated
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
function bindTask(a: Algorithm): void {
  void router.push({ path: '/tasks',
    query: { create: '1', algorithmId: a.id, algorithmVersion: String(a.version) } })
}

const drawerOpen = computed({
  get: () => detail.value !== null,
  set: (v: boolean) => { if (!v) detail.value = null },
})
function openDetail(a: Algorithm): void {
  selectRow({ id: a.id })
  detail.value = store.items.find((x) => x.id === a.id) ?? a
  store.select(a.id)
}

onMounted(refresh)
</script>

<template>
  <AdminPageContainer title="算法中心"
    subtitle="接入考生：注册算法版本，试运行通过后绑定任务逐帧运行">
    <!-- 紧凑筛选条：类型是找算法的过滤器，不是说明墙 -->
    <div class="toolbar" data-testid="algorithm-types">
      <div class="filters" role="tablist" aria-label="按算法类型筛选">
        <button type="button" class="chip" :class="{ active: filter === 'all' }"
          data-testid="filter-all" @click="filter = 'all'">
          全部 <span class="count">{{ countOf('all') }}</span>
        </button>
        <button v-for="t in TYPES" :key="t.key" type="button" class="chip"
          :class="{ active: filter === t.key }" :data-testid="`filter-${t.key}`"
          :title="`${t.stateLabel} · 输入 ${t.input} · 输出 ${t.output}`"
          @click="filter = t.key">
          <span class="dot" :class="t.state" />{{ t.label }}
          <span class="count">{{ countOf(t.key) }}</span>
        </button>
      </div>
      <div class="toolbar-actions">
        <AwButton variant="primary" data-testid="open-ai-exam" @click="router.push('/ai-exam')">六类对象 AI 考试</AwButton>
        <AwInput v-model="keyword" placeholder="搜索算法名称" class="search" />
        <AwButton data-testid="algorithms-refresh" :loading="store.loading" @click="refresh">刷新</AwButton>
        <AwButton variant="primary" data-testid="algorithms-new" @click="openCreate">注册算法</AwButton>
      </div>
    </div>

    <p v-if="store.error" class="error" role="alert" data-testid="algorithms-error">
      算法加载失败：{{ store.error }}
    </p>
    <p v-else-if="notice" role="status">{{ notice }}</p>

    <!-- 主区：算法列表，用户来这页就是找算法并操作它 -->
    <section class="list" data-testid="algorithms-panel">
      <header class="row head">
        <span class="c-name">名称</span><span class="c-type">类型</span>
        <span class="c-ver">版本</span><span class="c-state">状态</span>
        <span class="c-ops">操作</span>
      </header>
      <article v-for="a in visible" :key="a.id" class="row"
        :data-testid="`algorithm-row-${a.id}`" @click="openDetail(a)">
        <span class="c-name">
          <strong>{{ a.name }}</strong>
          <small>{{ algorithmProtocolLabel(a.protocol) }} 协议</small>
        </span>
        <span class="c-type">
          <span class="dot" :class="typeOf(a).state" />{{ typeOf(a).label }}
        </span>
        <span class="c-ver">v{{ a.version }}</span>
        <span class="c-state">
          <AwStatusTag :status="healthStatus(a.health)" :label="algorithmHealthLabel(a.health)" />
        </span>
        <span class="c-ops" @click.stop>
          <AwButton size="small" :data-testid="`trial-${a.id}`"
            :loading="store.checkingId === a.id" @click="trialRun(a)">试运行</AwButton>
          <AwButton size="small" :data-testid="`bind-${a.id}`" @click="bindTask(a)">绑定任务</AwButton>
          <AwButton size="small" :data-testid="`detail-${a.id}`" @click="openDetail(a)">详情</AwButton>
        </span>
      </article>
      <div v-if="!visible.length && !store.loading" class="empty">
        <p>{{ store.items.length ? '该类型下暂无算法' : '暂无算法' }}</p>
        <AwButton variant="primary" @click="openCreate">注册第一个算法</AwButton>
      </div>
    </section>

    <!-- 注册弹窗：先选类型，出入参随选择动态展示，未接入禁用说明 -->
    <AwDialog v-model="dialogOpen" :title="editing ? '编辑算法' : '注册算法'"
      width="min(680px, 94vw)" :confirm-loading="saving"
      :confirm-text="editing ? '保存' : '注册'" @confirm="save">
      <div class="form">
        <label>算法类型</label>
        <div class="type-picker" data-testid="type-picker">
          <button v-for="t in TYPES" :key="t.key" type="button" class="type-option"
            :class="{ active: formTypeKey === t.key, disabled: !t.registrable && !editing }"
            :disabled="!t.registrable && !editing" :data-testid="`pick-${t.key}`"
            @click="pickType(t)">
            <span class="dot" :class="t.state" />{{ t.label }}
            <small>{{ t.stateLabel }}</small>
          </button>
        </div>
        <div class="contract-note" data-testid="contract-note">
          <p><label>输入</label>{{ formType.input }}</p>
          <p><label>输出</label>{{ formType.output }}</p>
          <p><label>测什么</label>{{ formType.metric }}</p>
          <p v-if="formType.disabledReason && !formType.registrable" class="warn">
            {{ formType.disabledReason }}
          </p>
        </div>
        <label>名称</label>
        <AwInput v-model="formName" placeholder="算法名称" />
        <label>接入协议</label>
        <AwSelect v-model="formProtocol" :options="[
          { label: '算法进程包（逐帧试运行）', value: 'process' },
          { label: 'HTTP', value: 'http' },
          { label: 'gRPC', value: 'grpc' },
          { label: 'ROS 2', value: 'ros2' },
          { label: 'MCP', value: 'mcp' },
          { label: '无协议（未接入）', value: 'none' },
        ]" />
        <label>输入输出契约（JSON，已按类型预填，可改）</label>
        <AwInput v-model="formContract" type="textarea" :rows="6" />
        <label>参数（JSON，可选；进程包声明 runtime 与 package）</label>
        <AwInput v-model="formParams" type="textarea" :rows="3" placeholder="{}" />
      </div>
    </AwDialog>

    <!-- 详情抽屉：契约出入参 + 执行槽状态 + 下一步操作 -->
    <AwDrawer v-model="drawerOpen" :title="detail?.name ?? '算法详情'"
      size="min(520px, 94vw)" data-testid="algorithm-detail-drawer">
      <div v-if="detail" class="detail" data-testid="algorithms-detail">
        <div class="detail-meta">
          <AwStatusTag :status="healthStatus(detail.health)"
            :label="algorithmHealthLabel(detail.health)" />
          <span>{{ typeOf(detail).label }} · {{ algorithmProtocolLabel(detail.protocol) }} · v{{ detail.version }}</span>
          <span v-if="detail.history.length" class="hint">
            历史版本 {{ detail.history.map((h) => `v${String(h.version ?? '?')}`).join('、') }}
          </span>
        </div>
        <h4>契约出入参</h4>
        <p><label>输入</label>{{ typeOf(detail).input }}</p>
        <p><label>输出</label>{{ typeOf(detail).output }}</p>
        <p><label>测什么</label>{{ typeOf(detail).metric }}</p>
        <pre class="json">{{ JSON.stringify(detail.contract, null, 2) }}</pre>
        <template v-if="detail.healthDetail">
          <h4>最近一次试运行 <span class="hint">{{ detail.healthDetail.checkedAt }}</span></h4>
          <p v-for="c in detail.healthDetail.checks" :key="c.name">
            <AwStatusTag :status="c.passed ? 'success' : 'danger'"
              :label="c.passed ? '通过' : '失败'" />
            {{ c.name }} · {{ c.detail }}
          </p>
        </template>
        <h4>执行槽</h4>
        <p class="hint" data-testid="algorithm-slot">
          单执行槽运行算法：任务争抢执行槽，争抢不到进入等待队列（先进先出，可查位置），
          运行结束释放给下一个任务；超时或崩溃降级安全停车并记录。
          实时占用状态后端接口未接入，此处不显示假状态。
        </p>
        <div class="detail-ops">
          <AwButton variant="primary" :loading="store.checkingId === detail.id"
            @click="trialRun(detail)">试运行</AwButton>
          <AwButton @click="bindTask(detail)">绑定任务</AwButton>
          <AwButton @click="openEdit(detail)">编辑</AwButton>
        </div>
      </div>
    </AwDrawer>
  </AdminPageContainer>
</template>

<style scoped>
.toolbar { display: flex; flex-wrap: wrap; gap: 12px; align-items: center;
  justify-content: space-between; margin-bottom: 12px; }
.filters { display: flex; flex-wrap: wrap; gap: 6px; }
.chip { display: inline-flex; align-items: center; gap: 6px; padding: 6px 12px;
  border: 0; border-radius: 999px; cursor: pointer; font-size: 13px;
  color: inherit; background: var(--glass-bg-soft); transition: background .18s; }
.chip:hover { background: var(--bench-surface-3); }
.chip.active { background: var(--bench-accent-dim); color: var(--aw-color-primary); }
.chip .count { opacity: .55; font-variant-numeric: tabular-nums; }
.dot { width: 7px; height: 7px; border-radius: 50%; background: #8a8f98; flex: none; }
.dot.on { background: #57d98d; } .dot.mid { background: #ffd479; }
.toolbar-actions { display: flex; gap: 8px; align-items: center; }
.search { width: 200px; }
.error { color: var(--aw-color-danger); }
.list { border-radius: 14px; background: var(--glass-bg); padding: 6px 16px; }
.row { display: grid; align-items: center; gap: 12px; padding: 10px 4px;
  grid-template-columns: minmax(220px, 1fr) 130px 70px 190px 280px; }
.row.head { font-size: 12px; opacity: .55; padding-top: 12px; }
article.row { cursor: pointer; border-radius: 10px; }
article.row:hover { background: var(--glass-bg-soft); }
.c-name { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.c-name strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.c-name small { opacity: .55; font-size: 12px; }
.c-type { display: inline-flex; align-items: center; gap: 6px; }
.c-ops { display: flex; gap: 6px; justify-content: flex-end; }
.empty { display: flex; flex-direction: column; align-items: center; gap: 12px;
  padding: 44px 0; opacity: .9; }
.form { display: flex; flex-direction: column; gap: 8px; }
.form > label { color: var(--aw-color-text-secondary); font-size: var(--aw-font-size-md); }
.type-picker { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.type-option { display: flex; align-items: center; gap: 6px; padding: 10px 12px;
  border: 0; border-radius: 10px; cursor: pointer; color: inherit; font-size: 14px;
  background: var(--glass-bg-soft); text-align: left; }
.type-option small { margin-left: auto; opacity: .55; font-size: 11px; }
.type-option.active { background: var(--bench-accent-dim); color: var(--aw-color-primary); }
.type-option.disabled { opacity: .45; cursor: not-allowed; }
.contract-note { padding: 10px 14px; border-radius: 10px;
  background: var(--glass-bg-soft); font-size: 13px; }
.contract-note p, .detail p { margin: 4px 0; }
.contract-note label, .detail p label { display: inline-block; width: 52px; opacity: .55; }
.warn { color: var(--aw-color-warning); }
.detail-meta { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.detail h4 { margin: 18px 0 8px; }
.detail .hint { opacity: .65; font-size: 13px; }
.json { max-height: 260px; margin: 8px 0 0; overflow: auto; padding: 10px;
  border-radius: 8px; background: var(--glass-bg-soft); font-size: 12px; }
.detail-ops { display: flex; gap: 8px; margin-top: 20px; }
@media (max-width: 900px) {
  .row { grid-template-columns: 1fr 110px 60px; }
  .c-state, .c-ops { grid-column: 1 / -1; justify-content: flex-start; }
  .type-picker { grid-template-columns: repeat(2, 1fr); }
}
</style>
