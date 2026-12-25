<!-- src/modules/resource-library/views/ResourceLibraryView.vue — P16 管理业务：资源库真实页。
  车辆/传感器/环境资源的配置、版本、能力、校验、引用与导入导出。
  能力由后端从真实配置派生，前端只展示。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  dynamicsProfileSummary, dynamicsProfileVersions, nativeBlueprint, nativeMassSettings,
  type TargetCarlaVersion,
} from '../nativeMass'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import {
  AwButton, AwDialog, AwEmpty, AwInput, AwPanel, AwSelect, AwTable, AwTabs,
  confirmDialog, toast,
} from '../../../shared/components'
import {
  useResourceLibraryStore, resourceCapabilitySummary, resourceTypeLabel,
} from '../stores/resourceLibrary'
import { VEHICLE_MODEL_CATALOG, SENSOR_CAPABILITY, CAPABILITY_LEVEL_LABELS, WEATHERS, ROAD_STATES, LIGHTINGS, TIMES_OF_DAY } from '../../simulation/models/scene'
import type { ResourceType } from '../contracts/index'
import type { TabItem, TableColumnItem } from '../../../shared/components'
import VehiclePhysicsDetail from './VehiclePhysicsDetail.vue'
import AlgorithmsView from '../../algorithms/views/AlgorithmsView.vue'

const props = defineProps<{ resourceType?: ResourceType }>()
const router = useRouter() as ReturnType<typeof useRouter> | undefined
// 算法已独立为算法中心（考生不是考场资产）；旧 ?tab=algorithm 链接跳转过去。
if (new URLSearchParams(location.search).get('tab') === 'algorithm') {
  void router?.replace('/algorithms')
}
const store = useResourceLibraryStore()
const activeTab = ref(['vehicle','sensor','environment','algorithm'].includes(new URLSearchParams(location.search).get('tab') ?? '') ? new URLSearchParams(location.search).get('tab')! : '')
const algorithmTab = computed(() => !props.resourceType && activeTab.value === 'algorithm')
const currentType = computed(() => props.resourceType || (algorithmTab.value ? undefined : activeTab.value) || undefined)
const vehicleReadOnly = computed(() => currentType.value === 'vehicle')
const pageTitle = computed(() => props.resourceType === 'vehicle' ? '车辆档案（只读）'
  : props.resourceType ? `${resourceTypeLabel(props.resourceType)}资源` : '车辆与环境')
const selected = computed(() => {
  const item = store.selected
  return item && (!currentType.value || item.type === currentType.value) ? item : null
})

const tabs: TabItem[] = [
  { name: '', label: '全部' },
  { name: 'vehicle', label: '车辆' },
  { name: 'sensor', label: '传感器' },
  { name: 'environment', label: '环境' },
]

const columns: TableColumnItem[] = [
  { prop: 'name', label: '名称' },
  { prop: 'typeLabel', label: '类型', width: 90 },
  { prop: 'versionLabel', label: '版本', width: 80 },
  { prop: 'capability', label: '能力' },
]
const search = ref('')
const typeRows = computed(() =>
  store.items.filter((r) => !currentType.value || r.type === currentType.value))
const rows = computed(() => {
  const q = search.value.trim().toLowerCase()
  return typeRows.value
    .filter((r) => !q || [r.name, r.id, resourceTypeLabel(r.type), resourceCapabilitySummary(r)]
      .some((field) => field.toLowerCase().includes(q)))
    .map((r) => ({
      id: r.id,
      name: r.name,
      typeLabel: resourceTypeLabel(r.type),
      versionLabel: `v${r.version}`,
      capability: resourceCapabilitySummary(r),
    }))
})
/** 去工作站配置时带上选中资源，工作站据此定位要配的车辆/传感器/环境。 */
const workstationTarget = computed(() => ({
  path: '/',
  query: {
    ...(selected.value ? { resourceId: selected.value.id } : {}),
    resourceType: selected.value?.type ?? currentType.value ?? 'vehicle',
  },
}))
const createLabel = computed(() =>
  currentType.value ? `新建${resourceTypeLabel(currentType.value)}` : '新建资源')
const selectNotice = ref('')
/** 深链 ?select=<id>（如从场景/任务跳来）加载后定位该资源，找不到如实提示。 */
const route = useRoute() as { query: Record<string, unknown> } | undefined
let pendingSelect = typeof route?.query.select === 'string' && route.query.select.trim()
  ? route.query.select : null
watch(() => route?.query.select, (value) => {
  if (typeof value === 'string' && value.trim()) {
    pendingSelect = value
    if (store.items.length) applyPendingSelect()
  }
})
/** 页签写回 URL：刷新/分享链接后仍停在同一类资源，不回落到「全部」。 */
watch(() => route?.query.tab, (tab) => {
  const next = ['vehicle', 'sensor', 'environment'].includes(String(tab)) ? String(tab) : ''
  if (!props.resourceType && next !== activeTab.value) activeTab.value = next
})
watch(activeTab, (tab) => {
  if (!router || !route || props.resourceType) return
  const query: Record<string, string | undefined> = {}
  for (const [key, value] of Object.entries(route.query)) {
    if (typeof value === 'string') query[key] = value
  }
  if (tab) query.tab = tab
  else delete query.tab
  if (route.query.tab !== query.tab) void router.replace({ query })
})
function applyPendingSelect(): void {
  if (!pendingSelect) return
  const id = pendingSelect
  pendingSelect = null
  if (store.items.some((r) => r.id === id)) {
    onRowClick({ id })
  } else {
    selectNotice.value = '未找到对应的资源，请核对记录或刷新列表。'
  }
}

const createOpen = ref(false)
const editOpen = ref(false)
const importOpen = ref(false)
const saving = ref(false)
const formType = ref<ResourceType>('vehicle')
const formName = ref('')
const formModel = ref('ferrari-488')
const mass = ref('')
const massSource = ref('')
const massTargetVersion = ref<TargetCarlaVersion>('1.0')
const nativeMassMode = ref(false)
watch(formModel, () => {
  nativeMassMode.value = false
  mass.value = massSource.value = ''
}, { flush: 'sync' })
const formRole = ref<string | null>(null)
const formSensorType = ref('camera')
const formWeather = ref('clear')
const formFriction = ref<number | ''>(0.8)
const formConfigJson = ref('')
let editBase: { id: string; version: number; hasProfile: boolean } | null = null
const importJson = ref('')
const readingFile = ref(false)
let readSequence = 0

function resetImport() {
  ++readSequence
  readingFile.value = false
  importJson.value = ''
}
watch(importOpen, resetImport, { flush: 'sync' })
onBeforeUnmount(resetImport)

async function readImportFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !importOpen.value || saving.value) return
  resetImport()
  const sequence = readSequence
  if (file.size === 0 || file.size > 2 * 1024 * 1024) {
    toast.error('请选取非空的 JSON 文件，大小不超过 2 MiB')
    return
  }
  readingFile.value = true
  try {
    const content = await file.text()
    if (sequence === readSequence) importJson.value = content
  } catch {
    if (sequence === readSequence) toast.error('无法读取文件，请重新选择或粘贴 JSON')
  } finally {
    if (sequence === readSequence) readingFile.value = false
  }
}

function parseJson(text: string, label: string): Record<string, unknown> | null {
  const trimmed = text.trim()
  if (!trimmed) return {}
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

/** 创建用结构化字段拼 config（基础必填校验；详细规则以后端为准并透传错误）。 */
function buildCreateConfig(): Record<string, unknown> | null {
  if (formType.value === 'vehicle') {
    if (nativeMassMode.value) {
      const profile = nativeMassSettings(formModel.value, mass.value, massSource.value, massTargetVersion.value)
      if (!profile) toast.error('请提供质量 (0, 10000] kg 及单行来源，来源最长 160 字')
      return profile
    }
    const config: Record<string, unknown> = { model: formModel.value }
    if (formRole.value) config.role = formRole.value
    return config
  }
  if (formType.value === 'sensor') {
    return { sensorType: formSensorType.value }
  }
  const config: Record<string, unknown> = { weather: formWeather.value }
  if (formFriction.value !== '') config.friction = formFriction.value
  return config
}

function openCreate(): void {
  nativeMassMode.value = false
  mass.value = massSource.value = ''
  formType.value = (currentType.value || 'vehicle') as ResourceType
  formName.value = ''
  formModel.value = 'ferrari-488'
  formRole.value = null
  formSensorType.value = 'camera'
  formWeather.value = 'clear'
  formFriction.value = 0.8
  createOpen.value = true
}
async function saveCreate(): Promise<void> {
  const config = buildCreateConfig()
  if (!config) return
  saving.value = true
  try {
    const created = await store.create({ type: props.resourceType || formType.value, name: formName.value, config })
    toast.success(nativeMassMode.value
      ? `动力学档案已新建为 v${created.version}（目标 CARLA ${massTargetVersion.value}），任务入口可冻结绑定该版本`
      : `资源已创建（v${created.version}）`)
    createOpen.value = false
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    saving.value = false
  }
}
function openEdit(): void {
  const r = selected.value
  if (!r) return
  // Pin the version used to populate the form, even if the list refreshes while it is open.
  editBase = { id: r.id, version: r.version, hasProfile: 'physicsProfile' in r.config || 'nativePhysics' in r.config }
  formName.value = r.name
  formConfigJson.value = JSON.stringify(r.config, null, 2)
  editOpen.value = true
}
async function saveEdit(): Promise<void> {
  const r = selected.value
  if (!r || !editOpen.value || saving.value || r.id !== editBase?.id) return
  const config = parseJson(formConfigJson.value, '配置')
  if (!config) return
  const needsVersion = r.type === 'vehicle' && (editBase.hasProfile || 'physicsProfile' in config || 'nativePhysics' in config)
  saving.value = true
  try {
    const updated = await store.update(r.id, {
      name: formName.value, config, ...(needsVersion ? { expectedVersion: editBase.version } : {}),
    })
    toast.success(updated.version > editBase.version
      ? `资源已保存并升版：v${editBase.version} → v${updated.version}，旧版保留可冻结复现`
      : `资源已保存为 v${updated.version}（版本未递增，请核对后端回执）`)
    editOpen.value = false
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    saving.value = false
  }
}
async function onExport(): Promise<void> {
  const r = selected.value
  if (!r) return
  try {
    await store.exportOne(r.id)
    toast.success('资源已导出')
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
async function saveImport(): Promise<void> {
  if (!importOpen.value || readingFile.value || saving.value) return
  if (!importJson.value.trim()) {
    toast.error('请先选择文件或粘贴资源 JSON')
    return
  }
  const parsed = parseJson(importJson.value, '导入内容')
  if (!parsed) return
  const resource = parsed.resource && typeof parsed.resource === 'object'
    ? parsed.resource as Record<string, unknown> : parsed
  if (props.resourceType && resource.type !== props.resourceType) {
    toast.error(`本页仅可导入${resourceTypeLabel(props.resourceType)}资源，请前往对应资源页面导入`)
    return
  }
  saving.value = true
  try {
    // 后端接受裸资源对象或 {resource: {...}}；导入永远新建，不覆盖。
    await store.importOne(parsed)
    toast.success('资源已导入（新版本 v1）')
    importOpen.value = false
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    saving.value = false
  }
}
async function onDelete(): Promise<void> {
  const r = selected.value
  if (!r) return
  const ok = await confirmDialog({ message: `删除资源“${r.name}”？被场景/计划/任务引用时无法删除。`, title: '删除资源' })
  if (!ok) return
  try {
    await store.remove(r.id)
    toast.success('资源已删除')
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
async function refresh(): Promise<void> {
  try {
    await store.load(currentType.value as ResourceType | undefined)
    applyPendingSelect()
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
function onRowClick(row: Record<string, unknown>): void {
  selectNotice.value = ''
  const id = String(row.id)
  store.select(id)
  store.loadDetail(id).catch((e: unknown) => {
    toast.error(e instanceof Error ? e.message : String(e))
  })
}

watch([() => props.resourceType, currentType, activeTab], () => {
  search.value = ''
  selectNotice.value = ''
  store.select(null)
  createOpen.value = false
  editOpen.value = false
  importOpen.value = false
  formName.value = ''
  formConfigJson.value = ''
  importJson.value = ''
  formType.value = (currentType.value || 'vehicle') as ResourceType
  if (!algorithmTab.value) void refresh()
}, { immediate: true })
</script>

<template>
  <AdminPageContainer :title="pageTitle" :subtitle="props.resourceType ? `${resourceTypeLabel(props.resourceType)}资源的配置、版本、能力、引用与导入导出` : '车辆、传感器、环境档案；选中一项可带它去工作站配置'">
    <div class="p16-toolbar">
      <AwTabs v-if="!props.resourceType" v-model="activeTab" :tabs="tabs" />
      <AwInput
        v-if="!algorithmTab"
        v-model="search"
        class="resources-search"
        placeholder="搜索名称 / 类型 / 能力"
        aria-label="搜索资源"
      />
      <AwButton v-if="!vehicleReadOnly && !algorithmTab" variant="primary" data-testid="resources-new" @click="openCreate">{{ createLabel }}</AwButton>
      <AwButton v-if="!vehicleReadOnly && !algorithmTab" data-testid="resources-import-open" @click="importOpen = true">导入</AwButton>
      <span v-if="vehicleReadOnly" class="p16-hint" data-testid="vehicle-readonly-note">
        车辆与动力学参数在仿真工作站内配置，本页仅只读核对档案与版本。
      </span>
      <RouterLink
        v-if="vehicleReadOnly"
        class="primary-link"
        :to="workstationTarget"
        data-testid="resources-to-workstation"
      >去仿真工作站配置</RouterLink>
      <AwButton v-if="!algorithmTab" data-testid="resources-refresh" :loading="store.loading" @click="refresh">刷新</AwButton>
    </div>

    <AlgorithmsView v-if="algorithmTab" embedded />
    <AwPanel v-else title="资源列表" data-testid="resources-panel">
      <template #header-actions>
        <span v-if="!store.loading && !store.error" class="p16-hint">
          {{ search.trim() ? `筛选后 ${rows.length} 项` : `共 ${rows.length} 项` }}
        </span>
      </template>
      <p v-if="store.error" class="p16-error" role="alert" data-testid="resources-error">
        资源加载失败：{{ store.error }}
        <AwButton text data-testid="resources-retry" :loading="store.loading" @click="refresh">重试</AwButton>
      </p>
      <p v-else-if="selectNotice" role="status" class="p16-hint" data-testid="resources-select-notice">{{ selectNotice }}</p>
      <AwTable
        v-if="store.loading || rows.length"
        :columns="columns"
        :data="rows"
        :loading="store.loading"
        row-key="id"
        :border="false"
        highlight-current-row
        :current-row-key="store.selectedId ?? undefined"
        aria-label="选择资源查看详情"
        @row-click="onRowClick"
      />
      <!-- AwEmpty 的 actions 槽当前不渲染（共享组件问题），下一步操作放同级行。 -->
      <div v-else-if="!store.error" data-testid="resources-empty">
        <AwEmpty :description="search.trim() ? '没有匹配的资源' : vehicleReadOnly ? '暂无车辆档案' : '暂无资源'" />
        <div class="empty-actions">
          <AwButton v-if="search.trim()" variant="primary" data-testid="resources-empty-clear" @click="search = ''">清除搜索看全部</AwButton>
          <RouterLink v-else-if="vehicleReadOnly" class="primary-link" :to="workstationTarget" data-testid="resources-empty-workstation">去仿真工作站配置</RouterLink>
          <template v-else>
            <AwButton variant="primary" data-testid="resources-empty-new" @click="openCreate">{{ createLabel }}</AwButton>
            <AwButton data-testid="resources-empty-import" @click="importOpen = true">导入 JSON</AwButton>
          </template>
        </div>
      </div>
      <p v-if="!store.loading && !store.error && rows.length && !selected" class="p16-hint" data-testid="resources-pick-hint">
        点选一行查看详情，或带它去工作站配置。
      </p>
    </AwPanel>

    <AwPanel v-if="selected && !algorithmTab" title="资源详情" data-testid="resources-detail">
      <p>名称：{{ selected.name }}</p>
      <p>类型：{{ resourceTypeLabel(selected.type) }} · 版本：v{{ selected.version }}</p>
      <p>能力：{{ resourceCapabilitySummary(selected) }}</p>
      <VehiclePhysicsDetail :key="selected.id + ':' + selected.version" :resource="selected">
        <details>
          <summary>配置原文（JSON）</summary>
          <pre class="p16-json">{{ JSON.stringify(selected.config, null, 2) }}</pre>
        </details>
      </VehiclePhysicsDetail>
      <p v-if="store.detail">
        引用：{{ store.detail.referenceCount }} 处
        <span v-if="store.detail.referencedBy.length">
          （{{ store.detail.referencedBy.map((r) => `${r.type}“${r.name ?? r.id}”`).join('、') }}）
        </span>
      </p>
      <div v-if="dynamicsProfileVersions(selected).length" data-testid="dynamics-version-history">
        <p>动力学档案版本（任务入口可选历史版冻结复现，升版不影响已绑定任务）：</p>
        <ul>
          <li v-for="row in dynamicsProfileVersions(selected)" :key="row.version">
            v{{ row.version }}{{ row.current ? '（当前版）' : '（历史版）' }} · {{ dynamicsProfileSummary(row.profile) }}
            · 来源 {{ row.profile.source }}
          </li>
        </ul>
      </div>
      <p v-if="selected.history.length">
        历史版本：{{ selected.history.map((h) => `v${String(h.version ?? '?')}`).join('、') }}（旧版配置保留，不可原地改）
      </p>
      <div class="p16-actions">
        <RouterLink class="primary-link" :to="workstationTarget" data-testid="resources-detail-workstation">
          带此{{ resourceTypeLabel(selected.type) }}去工作站配置
        </RouterLink>
        <AwButton v-if="selected.type !== 'vehicle'" data-testid="resources-edit" @click="openEdit">编辑</AwButton>
        <AwButton data-testid="resources-export" @click="onExport">导出 JSON</AwButton>
        <AwButton v-if="selected.type !== 'vehicle'" variant="danger" data-testid="resources-delete" @click="onDelete">删除</AwButton>
      </div>
    </AwPanel>

    <AwDialog
      v-model="createOpen"
      title="新建资源"
      :confirm-loading="saving"
      @confirm="saveCreate"
    >
      <div class="p16-form">
        <label>类型</label>
        <span v-if="props.resourceType" data-testid="resources-fixed-type">{{ resourceTypeLabel(props.resourceType) }}</span>
        <AwSelect
          v-else
          v-model="formType"
          :options="[
            { label: '车辆', value: 'vehicle' },
            { label: '传感器', value: 'sensor' },
            { label: '环境', value: 'environment' },
          ]"
        />
        <label>名称</label>
        <AwInput v-model="formName" placeholder="资源名称" />
        <template v-if="formType === 'vehicle'">
          <label>车辆模型</label>
          <AwSelect
            v-model="formModel"
            :options="[...VEHICLE_MODEL_CATALOG.map((m) => ({ label: `${m.label}（${m.engine === 'carla' ? 'CARLA 蓝图' : '仅编辑预览'}）`, value: m.id })),
              { label: '越野型多用途车（自车）', value: 'nissan-patrol' }]"
          />
          <label v-if="nativeBlueprint(formModel)"><input v-model="nativeMassMode" type="checkbox" /> 动力学档案（仅质量）</label>
          <template v-if="nativeMassMode">
            <label>质量 kg · 大于 0 且不超过 10000</label>
            <AwInput v-model="mass" type="number" placeholder="无预设值，请输入试验质量" />
            <label>来源及试验工况</label>
            <AwInput v-model="massSource" placeholder="填写实测记录编号或注明合成试验与依据" />
            <label>目标 CARLA 版本</label>
            <AwSelect v-model="massTargetVersion" aria-label="目标 CARLA 版本" :clearable="false"
              :options="[{ label: 'CARLA 1.0', value: '1.0' }, { label: 'CARLA 0.9.16', value: '0.9.16' }]" />
            <p>保存后生成 v1 档案，仍未应用。正式任务必须冻结绑定动力学档案；仅匹配 {{ nativeBlueprint(formModel) }} 的任务可在初始化时写入，停止时恢复原值。更多参数请在仿真工作站动力学弹窗配置。</p>
          </template>
          <template v-else>
          <label>角色（可选，须与模型角色一致）</label>
          <AwSelect
            v-model="formRole"
            :options="[
              { label: '不指定', value: '' },
              { label: '自车 ego', value: 'ego' },
              { label: '交通 traffic', value: 'traffic' },
            ]"
            placeholder="不指定"
          />
          </template>
        </template>
        <template v-if="formType === 'sensor'">
          <label>传感器类型（P11 能力表）</label>
          <AwSelect
            v-model="formSensorType"
            :options="SENSOR_CAPABILITY.map((s) => ({ label: `${s.type}（CARLA ${CAPABILITY_LEVEL_LABELS[s.carla]}）`, value: s.type }))"
          />
        </template>
        <template v-if="formType === 'environment'">
          <label>天气（必填）</label>
          <AwSelect
            v-model="formWeather"
            :options="WEATHERS.map((w) => ({ label: w, value: w }))"
          />
          <label>摩擦系数（0.1–0.9，场景配置值）</label>
          <AwInput v-model="formFriction" type="number" placeholder="0.8" />
        </template>
      </div>
    </AwDialog>

    <AwDialog
      v-model="editOpen"
      title="编辑资源"
      :confirm-loading="saving"
      @confirm="saveEdit"
    >
      <div class="p16-form">
        <label>名称</label>
        <AwInput v-model="formName" placeholder="资源名称" />
        <label>配置 JSON（修改后自动升版，旧版配置保留）</label>
        <AwInput v-model="formConfigJson" type="textarea" placeholder='{"model": "sedan"}' />
        <p v-if="selected?.type === 'vehicle'" class="p16-hint">
          车辆可填写 model、role、notes。物理档案 physicsProfile 与编辑器参数 dynamics 不能同时填写。
          更新档案时请替换完整档案和摘要。移除档案、更换蓝图或来源类型需另建资源。保存后不会修改仿真车辆。
        </p>
        <p v-else class="p16-hint">
          sensor：sensorType / params / mount；
          environment：weather / friction / rain / fog / snow / roadState / clockTime / lighting / timeOfDay。
          （roadState：{{ ROAD_STATES.join(', ') }}；lighting：{{ LIGHTINGS.join(', ') }}；timeOfDay：{{ TIMES_OF_DAY.join(', ') }}）
        </p>
      </div>
    </AwDialog>

    <AwDialog
      v-model="importOpen"
      title="导入资源"
      :confirm-loading="saving || readingFile"
      @confirm="saveImport"
    >
      <div class="p16-form">
        <label>选择本地资源文件（JSON，最多 2 MiB）
          <input type="file" accept=".json,application/json" :disabled="saving"
            data-testid="resources-import-file" @change="readImportFile" />
        </label>
        <label>{{ readingFile ? '正在读取文件…' : '核对文件内容或粘贴资源 JSON' }}</label>
        <AwInput v-model="importJson" type="textarea" :disabled="saving || readingFile"
          placeholder='{"type": "vehicle", "name": "...", "config": {...}}' />
        <p v-if="currentType === 'vehicle'" class="p16-hint">
          物理参数随车辆资源的 config.physicsProfile 一起导入，仅登记供核对，不会应用到车辆。
        </p>
        <p class="p16-hint">导入永远新建资源（新 id、版本 v1），不覆盖已有资源。</p>
      </div>
    </AwDialog>
  </AdminPageContainer>
</template>

<style scoped>
.p16-toolbar {
  display: flex;
  gap: var(--aw-space-md);
  align-items: center;
  margin-bottom: var(--aw-space-md);
  flex-wrap: wrap;
}
.p16-actions {
  display: flex;
  gap: var(--aw-space-md);
  margin-top: var(--aw-space-md);
}
.p16-form {
  display: flex;
  flex-direction: column;
  gap: var(--aw-space-sm);
}
.p16-form label {
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-md);
}
.p16-form input[type="file"] {
  display: block;
  margin-top: var(--aw-space-xs);
  max-width: 100%;
}
.p16-error {
  color: var(--aw-color-danger);
}
.p16-hint {
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-sm);
}
.resources-search { width: min(280px, 100%); }
.empty-actions { display: flex; justify-content: center; gap: var(--aw-space-sm); padding-bottom: var(--aw-space-md); }
.primary-link {
  display: inline-flex;
  align-items: center;
  padding: 6px 14px;
  border-radius: var(--aw-radius-sm, 6px);
  background: var(--aw-color-primary);
  color: #fff;
  text-decoration: none;
  font-weight: var(--aw-font-weight-medium);
  white-space: nowrap;
}
.primary-link:hover { filter: brightness(1.12); }
.aw-table :deep(.el-table__row) { cursor: pointer; }
details summary { cursor: pointer; color: var(--aw-color-text-secondary); font-size: var(--aw-font-size-sm); }
.p16-json {
  background: var(--aw-color-panel-secondary);
  padding: var(--aw-space-sm);
  border-radius: var(--aw-radius-sm);
  overflow: auto;
  font-size: var(--aw-font-size-sm);
}
</style>
