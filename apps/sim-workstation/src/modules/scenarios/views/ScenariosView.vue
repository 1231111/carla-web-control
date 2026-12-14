<!-- src/modules/scenarios/views/ScenariosView.vue — P16 管理业务：场景库真实页。
  只做库管理（按项目/状态过滤、搜索、归属项目、改状态、改引用资源、打开工作站）；
  场景编辑器仍在工作站，本页不做场景编辑。 -->
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import { useRecordSelection } from '../../../app/layout/useRecordSelection'
import {
  AwButton, AwDialog, AwInput, AwPanel, AwSelect, AwStatusTag, AwTable, toast,
} from '../../../shared/components'
import { useScenariosStore, scenarioStatusLabel } from '../stores/scenarios'
import { api } from '../../../api'
import type { Project } from '../../../api'
import type { OptionItem, TableColumnItem } from '../../../shared/components'

const store = useScenariosStore()
const nativeSelected = computed(() => store.selected?.snapshotSchemaVersion === 'carla-native-bind-existing/1.0')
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
    engine: s.engine,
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
  <AdminPageContainer title="场景库" subtitle="按项目和发布状态筛选场景，选中场景后可管理归属或编辑草稿">
    <AwPanel title="场景列表" data-testid="scenarios-panel">
      <template #header-actions>
        <AwButton data-testid="scenarios-refresh" :loading="store.loading" @click="refresh">刷新</AwButton>
      </template>
      <div class="p16-toolbar">
        <AwInput v-model="store.search" placeholder="搜索名称 / 编码" aria-label="搜索场景" />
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
        <span v-if="!store.loading && !store.error" class="p16-hint">共 {{ rows.length }} 个场景</span>
      </div>
      <p v-if="store.error" class="p16-error" role="alert" data-testid="scenarios-error">{{ store.error }}</p>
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
        :empty-text="store.error ? '场景加载失败' : store.search ? '没有匹配的场景' : '暂无场景'"
        @row-click="selectRow"
      />
    </AwPanel>

    <AwPanel v-if="store.selected && rows.some(row => row.id === store.selectedId)" class="scenario-detail" title="场景详情" data-testid="scenarios-detail">
      <template #header-actions>
        <AwButton variant="primary" data-testid="scenarios-assign" @click="openAssign">归属 / 状态管理</AwButton>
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
      <p>引用资源 {{ store.selected.resourceIds?.join(', ') || '无' }}</p>
      <div class="p16-actions">
        <a v-if="!nativeSelected" href="/scenario-editor" target="_blank" rel="noopener" data-testid="scenarios-open-workstation">编辑场景草稿</a>
        <span v-else class="p16-hint" data-testid="native-scene-readonly">原生场景记录真实世界约束，仅供 Run 准备与执行，不进入草稿编辑器。</span>
        <RouterLink to="/sim-workstation">观察真实仿真会话</RouterLink>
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
.p16-toolbar .aw-input { width: min(280px, 100%); }
.p16-toolbar .aw-select { width: min(174px, 100%); }
.p16-toolbar .p16-hint { margin-left: auto; }
.scenario-detail { overflow-wrap: anywhere; }
.aw-table :deep(.el-table__row) { cursor: pointer; }
.p16-actions, .scenario-summary { gap: var(--aw-space-lg); }
.p16-hint, .scenario-summary span { color: var(--aw-color-text-secondary); font-size: var(--aw-font-size-sm); }
.p16-actions a {
  color: var(--aw-color-primary);
  text-decoration: none;
  font-weight: var(--aw-font-weight-medium);
}
.p16-actions a:hover { text-decoration: underline; }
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
