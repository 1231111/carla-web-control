<!-- src/modules/resource-library/views/ResourceLibraryView.vue — P16 管理业务：资源库真实页。
  车辆/传感器/环境资源的配置、版本、能力、校验、引用与导入导出。
  能力由后端从真实配置派生，前端只展示。 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import {
  AwButton, AwDialog, AwEmpty, AwInput, AwPanel, AwSelect, AwTable, AwTabs,
  confirmDialog, toast,
} from '../../../shared/components'
import {
  useResourceLibraryStore, resourceCapabilitySummary, resourceTypeLabel,
} from '../stores/resourceLibrary'
import { VEHICLE_MODEL_CATALOG, SENSOR_CAPABILITY, WEATHERS, ROAD_STATES, LIGHTINGS, TIMES_OF_DAY } from '../../simulation/models/scene'
import type { ResourceType } from '../../../api'
import type { TabItem, TableColumnItem } from '../../../shared/components'

const props = defineProps<{ resourceType?: ResourceType }>()
const store = useResourceLibraryStore()
const activeTab = ref('')
const currentType = computed(() => props.resourceType || activeTab.value || undefined)
const pageTitle = computed(() => props.resourceType ? `${resourceTypeLabel(props.resourceType)}资源` : '资源库')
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
const rows = computed(() =>
  store.items.filter((r) => !currentType.value || r.type === currentType.value).map((r) => ({
    id: r.id,
    name: r.name,
    typeLabel: resourceTypeLabel(r.type),
    versionLabel: `v${r.version}`,
    capability: resourceCapabilitySummary(r),
  })),
)

const createOpen = ref(false)
const editOpen = ref(false)
const importOpen = ref(false)
const saving = ref(false)
const formType = ref<ResourceType>('vehicle')
const formName = ref('')
const formModel = ref('ferrari-488')
const formRole = ref<string | null>(null)
const formSensorType = ref('camera')
const formWeather = ref('clear')
const formFriction = ref<number | ''>(0.8)
const formConfigJson = ref('')
const importJson = ref('')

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
    await store.create({ type: props.resourceType || formType.value, name: formName.value, config })
    toast.success('资源已创建')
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
  formName.value = r.name
  formConfigJson.value = JSON.stringify(r.config, null, 2)
  editOpen.value = true
}
async function saveEdit(): Promise<void> {
  const r = selected.value
  if (!r) return
  const config = parseJson(formConfigJson.value, '配置')
  if (!config) return
  saving.value = true
  try {
    await store.update(r.id, { name: formName.value, config })
    toast.success('资源已更新（配置变化时自动升版）')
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
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
function onRowClick(row: Record<string, unknown>): void {
  const id = String(row.id)
  store.select(id)
  store.loadDetail(id).catch((e: unknown) => {
    toast.error(e instanceof Error ? e.message : String(e))
  })
}

watch([() => props.resourceType, currentType], () => {
  store.select(null)
  createOpen.value = false
  editOpen.value = false
  importOpen.value = false
  formName.value = ''
  formConfigJson.value = ''
  importJson.value = ''
  formType.value = (currentType.value || 'vehicle') as ResourceType
  void refresh()
}, { immediate: true })
</script>

<template>
  <AdminPageContainer :title="pageTitle" :subtitle="props.resourceType ? `${resourceTypeLabel(props.resourceType)}资源的配置、版本、能力、引用与导入导出` : '车辆、传感器、环境资源的配置、版本、能力、校验、引用与导入导出'">
    <div class="p16-toolbar">
      <AwTabs v-if="!props.resourceType" v-model="activeTab" :tabs="tabs" />
      <AwButton variant="primary" data-testid="resources-new" @click="openCreate">新建资源</AwButton>
      <AwButton data-testid="resources-import-open" @click="importOpen = true">导入</AwButton>
      <AwButton data-testid="resources-refresh" :loading="store.loading" @click="refresh">刷新</AwButton>
    </div>

    <AwPanel title="资源列表" data-testid="resources-panel">
      <AwTable
        :columns="columns"
        :data="rows"
        :loading="store.loading"
        row-key="id"
        empty-text="暂无资源"
        @row-click="onRowClick"
      />
      <AwEmpty v-if="!store.loading && rows.length === 0" description="暂无资源" />
      <p v-if="store.error" class="p16-error" data-testid="resources-error">{{ store.error }}</p>
    </AwPanel>

    <AwPanel v-if="selected" title="资源详情" data-testid="resources-detail">
      <p>名称：{{ selected.name }}</p>
      <p>类型：{{ resourceTypeLabel(selected.type) }} · 版本：v{{ selected.version }}</p>
      <p>能力：{{ resourceCapabilitySummary(selected) }}</p>
      <p>配置：</p>
      <pre class="p16-json">{{ JSON.stringify(selected.config, null, 2) }}</pre>
      <p v-if="store.detail">
        引用：{{ store.detail.referenceCount }} 处
        <span v-if="store.detail.referencedBy.length">
          （{{ store.detail.referencedBy.map((r) => `${r.type}“${r.name ?? r.id}”`).join('、') }}）
        </span>
      </p>
      <p v-if="selected.history.length">
        历史版本：{{ selected.history.map((h) => `v${String(h.version ?? '?')}`).join('、') }}（旧版配置保留，不可原地改）
      </p>
      <div class="p16-actions">
        <AwButton data-testid="resources-edit" @click="openEdit">编辑</AwButton>
        <AwButton data-testid="resources-export" @click="onExport">导出 JSON</AwButton>
        <AwButton variant="danger" data-testid="resources-delete" @click="onDelete">删除</AwButton>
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
          <label>车辆模型（P08 车辆模型目录）</label>
          <AwSelect
            v-model="formModel"
            :options="VEHICLE_MODEL_CATALOG.map((m) => ({ label: `${m.label}（${m.lengthM ?? '尺寸因蓝图而异'}×${m.widthM ?? ''} m）`, value: m.id }))"
          />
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
        <template v-if="formType === 'sensor'">
          <label>传感器类型（P11 能力表）</label>
          <AwSelect
            v-model="formSensorType"
            :options="SENSOR_CAPABILITY.map((s) => ({ label: `${s.type}（Demo ${s.demo === 'supported' ? '支持' : '不支持'} / CARLA ${s.carla === 'supported' ? '支持' : '不支持'}）`, value: s.type }))"
          />
        </template>
        <template v-if="formType === 'environment'">
          <label>天气（必填）</label>
          <AwSelect
            v-model="formWeather"
            :options="WEATHERS.map((w) => ({ label: w, value: w }))"
          />
          <label>摩擦系数（0.1–0.9，仅 Demo 引擎生效）</label>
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
        <label>配置（JSON；改动后自动升版，旧版进历史；详细校验以后端为准）</label>
        <AwInput v-model="formConfigJson" type="textarea" placeholder='{"model": "sedan"}' />
        <p class="p16-hint">
          vehicle 可用键：model / role / dynamics / notes；sensor：sensorType / params / mount；
          environment：weather / friction / rain / fog / snow / roadState / clockTime / lighting / timeOfDay。
          （roadState：{{ ROAD_STATES.join(', ') }}；lighting：{{ LIGHTINGS.join(', ') }}；timeOfDay：{{ TIMES_OF_DAY.join(', ') }}）
        </p>
      </div>
    </AwDialog>

    <AwDialog
      v-model="importOpen"
      title="导入资源"
      :confirm-loading="saving"
      @confirm="saveImport"
    >
      <div class="p16-form">
        <label>资源 JSON（导出文件内容，或 {"resource": {...}}）</label>
        <AwInput v-model="importJson" type="textarea" placeholder='{"type": "vehicle", "name": "...", "config": {...}}' />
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
.p16-error {
  color: var(--aw-color-danger);
}
.p16-hint {
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-sm);
}
.p16-json {
  background: var(--aw-color-panel-secondary);
  padding: var(--aw-space-sm);
  border-radius: var(--aw-radius-sm);
  overflow: auto;
  font-size: var(--aw-font-size-sm);
}
</style>
