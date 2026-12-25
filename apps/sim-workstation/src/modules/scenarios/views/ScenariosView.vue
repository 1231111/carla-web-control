<!-- src/modules/scenarios/views/ScenariosView.vue — P16 管理业务：场景库真实页。
  只做库管理（按项目/状态过滤、搜索、归属项目、改状态、改引用资源、打开工作站）；
  场景编辑器仍在工作站，本页不做场景编辑。 -->
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import { useRecordSelection } from '../../../app/layout/useRecordSelection'
import {
  AwButton, AwDialog, AwEmpty, AwInput, AwPanel, AwSelect, AwStatusTag, AwTable, toast,
} from '../../../shared/components'
import { useScenariosStore, scenarioStatusLabel } from '../stores/scenarios'
import { api } from '../api/index'
import type { Project } from '../../projects/contracts/index'
import type { OptionItem, TableColumnItem } from '../../../shared/components'

const store = useScenariosStore()
const nativeSelected = computed(() => store.selected?.snapshotSchemaVersion === 'carla-native-bind-existing/1.0')
const archivedSelected = computed(() => store.selected?.status === 'archived')
/** 跨页必须带上选中场景，否则工作站/编辑器只能打开默认草稿，用户还要重选一遍。 */
const workstationTarget = computed(() => ({
  path: '/', query: { scenarioId: store.selected?.id ?? '' },
}))
const editorTarget = computed(() => ({
  path: '/scenario-editor', query: { scenarioId: store.selected?.id ?? '' },
}))
const hasFilter = computed(() =>
  !!(store.search.trim() || projectFilter.value || statusFilter.value))
function clearFilters(): void {
  store.search = ''
  if (projectFilter.value || statusFilter.value) {
    projectFilter.value = statusFilter.value = null
    void loadScenarios()
  }
}
function engineLabel(engine: string): string {
  if (/^carla$/i.test(engine)) return 'CARLA'
  if (/^demo$/i.test(engine)) return '演示（未接引擎）'
  return engine || '未知'
}
const projects = ref<Project[]>([])
const projectFilter = ref<string | null>(null)
const statusFilter = ref<string | null>(null)
const { notice, selectRow, loaded } = useRecordSelection({
  path: '/scenarios', label: '场景', records: () => store.items, select: store.select,
  resetFilters() {
    const filtered = !!(projectFilter.value || statusFilter.value)
    projectFilter.value = statusFilter.value = null
    store.search = ''
    return filtered
  },
  reload: loadScenarios,
})

const projectOptions = computed<OptionItem[]>(() => [
  { label: '全部项目', value: '' },
  { label: '未分配', value: '__unassigned' },
  ...projects.value.map((p) => ({ label: p.name, value: p.id })),
])
const projectNameOf = (projectId: string | null | undefined): string => {
  if (!projectId) return '未分配'
  return projects.value.find((p) => p.id === projectId)?.name ?? projectId
}

const columns: TableColumnItem[] = [
  { prop: 'name', label: '名称' },
  { prop: 'code', label: '编码', width: 180 },
  { prop: 'projectName', label: '所属项目', width: 160 },
  { prop: 'statusLabel', label: '状态', width: 100 },
  { prop: 'version', label: '版本', width: 80 },
  { prop: 'engine', label: '引擎', width: 100 },
]
const rows = computed(() =>
  store.filtered.map((s) => ({
    id: s.id,
    name: s.name,
    code: s.code ?? '',
    projectName: projectNameOf(s.projectId),
    statusLabel: scenarioStatusLabel(s.status),
    version: `v${s.version}`,
    engine: engineLabel(s.engine),
  })),
)

const dialogOpen = ref(false)
const formProjectId = ref<string | null>(null)
const formCode = ref('')
const formStatus = ref<string | null>(null)
const formResourceIds = ref('')
const saving = ref(false)

function openAssign(): void {
  const s = store.selected
  if (!s) return
  formProjectId.value = s.projectId ?? null
  formCode.value = s.code ?? ''
  formStatus.value = s.status ?? null
  formResourceIds.value = (s.resourceIds ?? []).join(', ')
  dialogOpen.value = true
}
async function saveAssignment(): Promise<void> {
  const s = store.selected
  if (!s) return
  saving.value = true
  try {
    // 后端 PUT 用空字符串 "" 作移回未分配的哨兵（null 与“未传”无法区分，
    // 见 A113；主代理自验时后端已补该哨兵）。
    const wantsUnassigned = formProjectId.value === '' || formProjectId.value === null
    const resourceIds = formResourceIds.value
      .split(',')
      .map((x) => x.trim())
      .filter(Boolean)
    await store.updateAssignment(s.id, {
      projectId: wantsUnassigned ? '' : formProjectId.value,
      code: formCode.value.trim() || undefined,
      status: formStatus.value ?? undefined,
      resourceIds,
    })
    toast.success('场景归属已更新')
    dialogOpen.value = false
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    saving.value = false
  }
}
async function loadProjects(): Promise<void> {
  try {
    const res = await api.listProjects()
    projects.value = res.projects ?? []
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
async function loadScenarios(): Promise<void> {
  try {
    const params: { projectId?: string; status?: string } = {}
    if (projectFilter.value) params.projectId = projectFilter.value
    if (statusFilter.value) params.status = statusFilter.value
    await store.load(params)
    loaded()
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
function refresh(): void {
  void loadProjects()
  void loadScenarios()
}

onMounted(refresh)
</script>

<template>
  <AdminPageContainer title="场景库" subtitle="选一个现成场景去工作站配置，或去场景编辑自己出题">
    <template #header-actions>
      <RouterLink class="primary-link" to="/scenario-editor" data-testid="scenarios-new-editor">去场景编辑出题</RouterLink>
    </template>
    <AwPanel title="场景列表" data-testid="scenarios-panel">
      <template #header-actions>
        <AwButton data-testid="scenarios-refresh" :loading="store.loading" @click="refresh">刷新</AwButton>
      </template>
      <div class="p16-toolbar">
        <AwInput v-model="store.search" placeholder="搜索名称 / 编码 / 地图 / 标签" aria-label="搜索场景" />
        <AwSelect
          v-model="projectFilter"
          :options="projectOptions"
          placeholder="全部项目"
          aria-label="按项目过滤"
          :disabled="store.loading"
          @change="loadScenarios"
        />
        <AwSelect
          v-model="statusFilter"
          :options="[
            { label: '全部状态', value: '' },
            { label: '草稿', value: 'draft' },
            { label: '已发布', value: 'active' },
            { label: '已归档', value: 'archived' },
          ]"
          placeholder="全部状态"
          aria-label="按状态过滤"
          :disabled="store.loading"
          @change="loadScenarios"
        />
        <AwButton v-if="hasFilter" text data-testid="scenarios-clear-filters" @click="clearFilters">清除筛选</AwButton>
        <span v-if="!store.loading && !store.error" class="p16-hint">
          {{ hasFilter ? `筛选后 ${rows.length} 个` : `共 ${rows.length} 个场景` }}
        </span>
      </div>
      <p v-if="store.error" class="p16-error" role="alert" data-testid="scenarios-error">
        场景加载失败：{{ store.error }}
        <AwButton text data-testid="scenarios-retry" :loading="store.loading" @click="refresh">重试</AwButton>
      </p>
      <p v-else-if="notice" role="status" class="p16-hint">{{ notice }}</p>
      <AwTable
        :columns="columns"
        :data="rows"
        :loading="store.loading"
        row-key="id"
        :border="false"
        max-height="45vh"
        highlight-current-row
        :current-row-key="store.selectedId ?? undefined"
        aria-label="选择场景查看详情"
        :empty-text="store.error ? '场景加载失败' : hasFilter ? '没有匹配的场景' : '暂无场景'"
        @row-click="selectRow"
      />
      <!-- AwEmpty 的 actions 槽当前不渲染（共享组件问题），下一步操作放同级行。 -->
      <div v-if="!store.loading && !store.error && rows.length === 0" data-testid="scenarios-empty">
        <AwEmpty :description="hasFilter ? '当前搜索/筛选下没有场景' : '场景库还是空的'" />
        <div class="empty-actions">
          <AwButton v-if="hasFilter" variant="primary" data-testid="scenarios-empty-clear" @click="clearFilters">清除筛选看全部</AwButton>
          <RouterLink v-else class="primary-link" to="/scenario-editor" data-testid="scenarios-empty-editor">去场景编辑出题</RouterLink>
        </div>
      </div>
      <p v-else-if="!store.loading && !store.error && rows.length && !store.selected" class="p16-hint" data-testid="scenarios-pick-hint">
        点选一行场景后，可带它去工作站配置或打开编辑。
      </p>
    </AwPanel>

    <AwPanel v-if="store.selected && rows.some(row => row.id === store.selectedId)" class="scenario-detail" title="场景详情" data-testid="scenarios-detail">
      <template #header-actions>
        <AwButton data-testid="scenarios-assign" @click="openAssign">归属 / 状态管理</AwButton>
      </template>
      <div class="scenario-summary">
        <strong>{{ store.selected.name }}</strong>
        <AwStatusTag
          :status="store.selected.status === 'active' ? 'success' : store.selected.status === 'archived' ? 'warning' : 'default'"
          :label="scenarioStatusLabel(store.selected.status)"
        />
        <span>{{ projectNameOf(store.selected.projectId) }}</span>
        <span>编码 {{ store.selected.code || '—' }}</span>
        <span>版本 v{{ store.selected.version }}</span>
      </div>
      <p class="p16-hint">
        引用资源 {{ store.selected.resourceIds?.length ? `${store.selected.resourceIds.length} 项（${store.selected.resourceIds.join(', ')}）` : '无' }}
      </p>
      <div class="p16-actions">
        <RouterLink
          v-if="!archivedSelected"
          class="primary-link"
          :to="workstationTarget"
          data-testid="scenarios-to-workstation"
        >用此场景去工作站配置</RouterLink>
        <span v-else class="p16-hint" data-testid="scenarios-archived-note">
          已归档场景不进入测试；先在「归属 / 状态管理」改回草稿或已发布。
        </span>
        <RouterLink
          v-if="!nativeSelected"
          class="secondary-link"
          :to="editorTarget"
          data-testid="scenarios-open-workstation"
        >编辑此场景</RouterLink>
        <span v-else class="p16-hint" data-testid="native-scene-readonly">原生场景记录真实世界约束，仅供 Run 准备与执行，不进入草稿编辑器。</span>
      </div>
    </AwPanel>

    <AwDialog
      v-model="dialogOpen"
      title="归属 / 状态管理"
      :confirm-loading="saving"
      @confirm="saveAssignment"
    >
      <div class="p16-form">
        <label>所属项目</label>
        <AwSelect
          v-model="formProjectId"
          :options="[
            { label: '未分配', value: '' },
            ...projects.map((p) => ({ label: p.name, value: p.id })),
          ]"
          placeholder="未分配"
        />
        <label>编码（项目内唯一）</label>
        <AwInput v-model="formCode" placeholder="场景编码" />
        <label>状态</label>
        <AwSelect
          v-model="formStatus"
          :options="[
            { label: '草稿', value: 'draft' },
            { label: '已发布', value: 'active' },
            { label: '已归档', value: 'archived' },
          ]"
          placeholder="请选择状态"
        />
        <label>引用资源 ID（用英文逗号分隔）</label>
        <AwInput v-model="formResourceIds" placeholder="resource-id-1, resource-id-2" />
      </div>
    </AwDialog>
  </AdminPageContainer>
</template>

<style scoped>
.p16-toolbar, .p16-actions, .scenario-summary {
  display: flex;
  gap: var(--aw-space-sm);
  align-items: center;
  flex-wrap: wrap;
}
.p16-toolbar { margin-bottom: var(--aw-space-md); }
.empty-actions { display: flex; justify-content: center; gap: var(--aw-space-sm); padding-bottom: var(--aw-space-md); }
.p16-toolbar .aw-input { width: min(280px, 100%); }
.p16-toolbar .aw-select { width: min(174px, 100%); }
.p16-toolbar .p16-hint { margin-left: auto; }
.scenario-detail { overflow-wrap: anywhere; }
.aw-table :deep(.el-table__row) { cursor: pointer; }
.p16-actions, .scenario-summary { gap: var(--aw-space-lg); }
.p16-hint, .scenario-summary span { color: var(--aw-color-text-secondary); font-size: var(--aw-font-size-sm); }
.primary-link, .secondary-link {
  display: inline-flex;
  align-items: center;
  padding: 6px 14px;
  border-radius: var(--aw-radius-sm, 6px);
  text-decoration: none;
  font-weight: var(--aw-font-weight-medium);
  white-space: nowrap;
}
.primary-link {
  background: var(--aw-color-primary);
  color: #fff;
}
.secondary-link {
  color: var(--aw-color-primary);
  border: 1px solid var(--aw-color-primary);
}
.primary-link:hover, .secondary-link:hover { filter: brightness(1.12); }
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
</style>
