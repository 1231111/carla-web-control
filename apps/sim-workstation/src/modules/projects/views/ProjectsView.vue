<!-- src/modules/projects/views/ProjectsView.vue — P16 管理业务：项目真实页。 -->
<script setup lang="ts">
import { computed, inject, onMounted, ref } from 'vue'
import { routeLocationKey } from 'vue-router'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import {
  AwButton, AwDialog, AwEmpty, AwInput, AwPanel, AwSelect, AwStatusTag,
  confirmDialog, toast,
} from '../../../shared/components'
import { useProjectsStore, projectStatusLabel } from '../stores/projects'
import { sectionDestination } from '../../../app/layout/nav'

const store = useProjectsStore()
const route = inject(routeLocationKey, null)
const statusFilter = ref<string | null>(null)

const search = ref('')
const rows = computed(() => {
  const q = search.value.trim().toLocaleLowerCase()
  return store.items.filter((p) => !q
    || [p.code, p.name, p.description ?? ''].some((v) => v.toLocaleLowerCase().includes(q)))
})
const filtering = computed(() => !!search.value.trim() || !!statusFilter.value)
function clearFilters(): void {
  search.value = ''
  statusFilter.value = null
  void refresh()
}

const dialogOpen = ref(false)
const editingId = ref<string | null>(null)
const formCode = ref('')
const formName = ref('')
const formDescription = ref('')
const saving = ref(false)

function openCreate(): void {
  editingId.value = null
  formCode.value = ''
  formName.value = ''
  formDescription.value = ''
  dialogOpen.value = true
}
function openEdit(target?: typeof store.selected): void {
  const p = target ?? store.selected
  if (!p) return
  editingId.value = p.id
  formCode.value = p.code
  formName.value = p.name
  formDescription.value = p.description ?? ''
  dialogOpen.value = true
}
async function save(): Promise<void> {
  saving.value = true
  try {
    if (editingId.value) {
      await store.update(editingId.value, { name: formName.value, description: formDescription.value })
      toast.success('项目已更新')
    } else {
      await store.create({
        code: formCode.value.trim() || undefined,
        name: formName.value,
        description: formDescription.value,
      })
      toast.success('项目已创建')
    }
    dialogOpen.value = false
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    saving.value = false
  }
}
async function onArchive(target?: typeof store.selected): Promise<void> {
  const p = target ?? store.selected
  if (!p) return
  const ok = await confirmDialog({ message: `归档项目“${p.name}”？归档后不可再新建场景/计划/任务。`, title: '归档项目' })
  if (!ok) return
  try {
    await store.archive(p.id)
    toast.success('项目已归档')
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
async function onDelete(target?: typeof store.selected): Promise<void> {
  const p = target ?? store.selected
  if (!p) return
  const ok = await confirmDialog({ message: `删除项目“${p.name}”？有关联场景/计划/任务时无法删除。`, title: '删除项目' })
  if (!ok) return
  try {
    await store.remove(p.id)
    toast.success('项目已删除')
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
async function refresh(): Promise<void> {
  try {
    await store.load(statusFilter.value ?? undefined)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
async function onFilterChange(): Promise<void> {
  await refresh()
}
function onRowClick(row: { id: string }): void {
  const id = row.id
  store.loadDetail(id).catch((e: unknown) => {
    toast.error(e instanceof Error ? e.message : String(e))
  })
}

onMounted(async () => {
  const id = route?.query.projectId
  await refresh()
  if (id && route?.path === '/projects' && !store.error && store.items.some(p => p.id === id)) {
    onRowClick({ id: String(id) })
  }
})
</script>

<template>
  <AdminPageContainer title="项目" subtitle="项目的创建、编辑、归档与关联计数">
    <div class="p16-toolbar">
      <AwInput v-model="search" placeholder="搜索编码、名称或描述" aria-label="搜索项目" data-testid="projects-search" />
      <AwSelect
        v-model="statusFilter"
        :options="[
          { label: '全部状态', value: '' },
          { label: '进行中', value: 'active' },
          { label: '已归档', value: 'archived' },
        ]"
        placeholder="全部状态"
        aria-label="按状态过滤"
        @change="onFilterChange"
      />
      <AwButton variant="primary" data-testid="projects-new" @click="openCreate">新建项目</AwButton>
      <AwButton data-testid="projects-refresh" :loading="store.loading" @click="refresh">刷新</AwButton>
    </div>

    <AwPanel title="项目列表" data-testid="projects-panel">
      <p class="p16-hint" role="status">显示 {{ rows.length }} / {{ store.items.length }} 个项目，点击行查看详情与关联计数。</p>
      <template v-if="!store.loading && !rows.length && filtering">
        <AwEmpty description="没有符合筛选条件的项目" />
        <div class="empty-next"><AwButton data-testid="projects-clear-filters" @click="clearFilters">清除搜索与筛选</AwButton></div>
      </template>
      <template v-else-if="!store.loading && !rows.length">
        <AwEmpty description="暂无项目" />
        <div class="empty-next"><span class="p16-hint">下一步：新建项目后，才能在该项目下建场景、计划与任务。</span>
          <AwButton variant="primary" data-testid="projects-empty-new" @click="openCreate">新建项目</AwButton></div>
      </template>
      <div v-else class="p16-table-wrap">
        <table class="p16-table" data-testid="projects-table">
          <thead><tr><th scope="col">编码</th><th scope="col">名称</th><th scope="col">状态</th><th scope="col">更新时间</th><th scope="col">操作</th></tr></thead>
          <tbody>
            <tr v-for="p in rows" :key="p.id" data-testid="project-row" :class="{ selected: store.selectedId === p.id }" @click="onRowClick(p)">
              <td>{{ p.code }}</td>
              <td>{{ p.name }}</td>
              <td><AwStatusTag :status="p.status === 'archived' ? 'warning' : 'success'" :label="projectStatusLabel(p.status)" /></td>
              <td>{{ p.updatedAt }}</td>
              <td class="p16-row-actions" @click.stop>
                <RouterLink :to="sectionDestination('tasks', p.id)" :data-testid="`project-row-tasks-${p.id}`">任务</RouterLink>
                <RouterLink :to="sectionDestination('test-plans', p.id)">计划</RouterLink>
                <button type="button" class="p16-link-button" @click="openEdit(p)">编辑</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="store.error" class="p16-error" data-testid="projects-error">{{ store.error }}
        <AwButton data-testid="projects-retry" :loading="store.loading" @click="refresh">重试</AwButton>
      </p>
    </AwPanel>

    <AwPanel v-if="store.selected" title="项目详情" data-testid="projects-detail">
      <p>编码：{{ store.selected.code }}</p>
      <p>名称：{{ store.selected.name }}</p>
      <p>描述：{{ store.selected.description || '—' }}</p>
      <p>
        状态：
        <AwStatusTag :status="store.selected.status === 'archived' ? 'warning' : 'success'" :label="projectStatusLabel(store.selected.status)" />
      </p>
      <p v-if="store.detail">
        关联：{{ store.detail.scenarioCount }} 个场景 · {{ store.detail.testPlanCount }} 个测试计划 ·
        {{ store.detail.testTaskCount }} 个测试任务
      </p>
      <p v-if="store.selected.status === 'archived'" class="p16-hint" data-testid="project-archived-next">
        该项目已归档，不能再新建场景/计划/任务；下一步可查看该项目的历史任务与计划。
      </p>
      <div class="p16-actions">
        <RouterLink class="p16-primary-link" :to="sectionDestination('tasks', store.selected.id)" data-testid="project-tasks">查看该项目任务 →</RouterLink>
        <RouterLink :to="sectionDestination('test-plans', store.selected.id)" data-testid="project-plans">查看该项目计划</RouterLink>
        <AwButton data-testid="projects-edit" @click="openEdit()">编辑</AwButton>
        <AwButton
          data-testid="projects-archive"
          :disabled="store.selected.status === 'archived'"
          @click="onArchive()"
        >
          归档
        </AwButton>
        <AwButton variant="danger" data-testid="projects-delete" @click="onDelete()">删除</AwButton>
      </div>
    </AwPanel>

    <AwDialog
      v-model="dialogOpen"
      :title="editingId ? '编辑项目' : '新建项目'"
      :confirm-loading="saving"
      @confirm="save"
    >
      <div class="p16-form">
        <label>编码（可选，不填按名字派生，全局唯一）</label>
        <AwInput v-model="formCode" placeholder="如 demo-project" :disabled="!!editingId" />
        <label>名称</label>
        <AwInput v-model="formName" placeholder="项目名称" />
        <label>描述</label>
        <AwInput v-model="formDescription" placeholder="项目描述（可选）" />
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
.p16-hint { color: var(--aw-color-text-secondary); font-size: var(--aw-font-size-sm); }
.p16-primary-link { font-weight: 600; }
.p16-table-wrap { overflow-x: auto; }
.p16-table { width: 100%; border-collapse: collapse; text-align: left; font-size: 12.5px; }
.p16-table th { color: var(--aw-color-text-secondary); background: var(--aw-color-panel-secondary); font-weight: 500; white-space: nowrap; }
.p16-table th, .p16-table td { padding: 8px 12px; border-bottom: 1px solid var(--aw-color-border); vertical-align: middle; }
.p16-table tbody tr { cursor: pointer; }
.p16-table tbody tr:hover, .p16-table tbody tr.selected { background: var(--aw-color-panel-secondary); }
.p16-row-actions { white-space: nowrap; }
.p16-row-actions a { margin-right: 12px; }
.p16-link-button { background: none; border: 0; padding: 0; color: var(--aw-color-info); cursor: pointer; font: inherit; }
.p16-toolbar :deep(.aw-select) { width: 200px; flex: 0 0 auto; }
.p16-toolbar :deep(.aw-input) { width: 240px; flex: 0 1 auto; }
.empty-next { display: flex; gap: var(--aw-space-md); align-items: center; justify-content: center; flex-wrap: wrap; padding-bottom: var(--aw-space-md); }
</style>
