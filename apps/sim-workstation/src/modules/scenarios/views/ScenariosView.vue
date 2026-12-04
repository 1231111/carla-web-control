<!-- src/modules/scenarios/views/ScenariosView.vue — P16 管理业务：场景库真实页。
  只做库管理（按项目/状态过滤、搜索、归属项目、改状态、改引用资源、打开工作站）；
  场景编辑器仍在工作站，本页不做场景编辑。 -->
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import {
  AwButton, AwDialog, AwEmpty, AwInput, AwPanel, AwSelect, AwStatusTag, AwTable, toast,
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
async function refresh(): Promise<void> {
  try {
    const res = await api.listProjects()
    projects.value = res.projects ?? []
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
  try {
    const params: { projectId?: string; status?: string } = {}
    if (projectFilter.value) params.projectId = projectFilter.value
    if (statusFilter.value) params.status = statusFilter.value
    await store.load(params)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
function onRowClick(row: Record<string, unknown>): void {
  store.select(String(row.id))
}

onMounted(() => {
  refresh()
})
</script>

<template>
  <AdminPageContainer title="场景库" subtitle="场景的列表、搜索、过滤与归属管理；场景编辑在工作站进行">
    <div class="p16-toolbar">
      <AwSelect
        v-model="projectFilter"
        :options="projectOptions"
        placeholder="全部项目"
        aria-label="按项目过滤"
        @change="refresh"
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
        @change="refresh"
      />
      <AwInput v-model="store.search" placeholder="搜索名称 / 编码" aria-label="搜索场景" />
      <AwButton data-testid="scenarios-refresh" :loading="store.loading" @click="refresh">刷新</AwButton>
    </div>

    <AwPanel title="场景列表" data-testid="scenarios-panel">
      <AwTable
        :columns="columns"
        :data="rows"
        :loading="store.loading"
        row-key="id"
        empty-text="暂无场景"
        @row-click="onRowClick"
      />
      <AwEmpty v-if="!store.loading && rows.length === 0" description="暂无场景" />
      <p v-if="store.error" class="p16-error" data-testid="scenarios-error">{{ store.error }}</p>
    </AwPanel>

    <AwPanel v-if="store.selected" title="场景详情" data-testid="scenarios-detail">
      <p>名称：{{ store.selected.name }}</p>
      <p>编码：{{ store.selected.code ?? '—' }}</p>
      <p>所属项目：{{ projectNameOf(store.selected.projectId) }}</p>
      <p>
        状态：
        <AwStatusTag
          :status="store.selected.status === 'active' ? 'success' : store.selected.status === 'archived' ? 'warning' : 'default'"
          :label="scenarioStatusLabel(store.selected.status)"
        />
      </p>
      <p>引用资源：{{ (store.selected.resourceIds ?? []).length ? (store.selected.resourceIds ?? []).join(', ') : '无' }}</p>
      <div class="p16-actions">
        <AwButton data-testid="scenarios-assign" @click="openAssign">归属 / 状态管理</AwButton>
        <a v-if="!nativeSelected" href="/scenario-editor" target="_blank" rel="noopener" data-testid="scenarios-open-workstation">
          <AwButton>编辑场景草稿</AwButton>
        </a>
        <p v-else data-testid="native-scene-readonly">原生场景为真实世界约束快照，仅供统一Run准备与执行，不进入草稿编辑器。</p>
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
        <label>引用资源 ID（逗号分隔，不存在的 ID 后端会报 400）</label>
        <AwInput v-model="formResourceIds" placeholder="resource-id-1, resource-id-2" />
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
</style>
