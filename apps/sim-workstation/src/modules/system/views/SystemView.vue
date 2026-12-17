<!-- src/modules/system/views/SystemView.vue — P16 管理业务：系统真实页。
  用户、角色、审计；当前身份切换器（Pinia store 存 actorId，api.ts 的 setApiActor
  在 request() 里带上 X-AW-User 头；默认不设置即种子 admin）。
  注意：切换身份后，工作站的场景保存也会按该身份校验——这是权限模型的正常行为。 -->
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import {
  AwButton, AwDialog, AwEmpty, AwInput, AwPanel, AwSelect, AwTable,
  confirmDialog, toast,
} from '../../../shared/components'
import { useSystemStore, userRoleLabel } from '../stores/system'
import type { UserRole } from '../../../api'
import type { TableColumnItem } from '../../../shared/components'

const store = useSystemStore()

const userColumns: TableColumnItem[] = [
  { prop: 'name', label: '名称' },
  { prop: 'roleLabel', label: '角色', width: 110 },
  { prop: 'id', label: 'ID' },
]
const userRows = computed(() =>
  store.users.map((u) => ({ id: u.id, name: u.name, roleLabel: userRoleLabel(u.role) })),
)

const auditColumns: TableColumnItem[] = [
  { prop: 'createdAt', label: '时间', width: 200 },
  { prop: 'actorName', label: '操作人', width: 120 },
  { prop: 'action', label: '动作', width: 130 },
  { prop: 'entityType', label: '对象类型', width: 120 },
  { prop: 'entityId', label: '对象 ID' },
  { prop: 'detail', label: '详情' },
]
const auditRows = computed(() =>
  store.auditLogs.map((e) => ({
    id: e.id,
    createdAt: e.createdAt,
    actorName: e.actorName,
    action: e.action,
    entityType: e.entityType,
    entityId: e.entityId,
    detail: e.detail,
  })),
)

const auditActorFilter = ref<string | null>(null)
const auditEntityFilter = ref<string | null>(null)

const dialogOpen = ref(false)
const editingId = ref<string | null>(null)
const formName = ref('')
const formRole = ref<UserRole>('viewer')
const saving = ref(false)

function openCreate(): void {
  editingId.value = null
  formName.value = ''
  formRole.value = 'viewer'
  dialogOpen.value = true
}
function openEdit(): void {
  const u = store.selectedUser
  if (!u) return
  editingId.value = u.id
  formName.value = u.name
  formRole.value = u.role
  dialogOpen.value = true
}
async function save(): Promise<void> {
  saving.value = true
  try {
    if (editingId.value) {
      await store.updateUser(editingId.value, { name: formName.value, role: formRole.value })
      toast.success('用户已更新')
    } else {
      await store.createUser({ name: formName.value, role: formRole.value })
      toast.success('用户已创建')
    }
    dialogOpen.value = false
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    saving.value = false
  }
}
async function onDelete(): Promise<void> {
  const u = store.selectedUser
  if (!u) return
  const ok = await confirmDialog({ message: `删除用户“${u.name}”（${userRoleLabel(u.role)}）？`, title: '删除用户' })
  if (!ok) return
  try {
    await store.deleteUser(u.id)
    toast.success('用户已删除')
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
async function refreshUsers(): Promise<void> {
  try {
    await store.loadUsers()
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
async function refreshAudit(): Promise<void> {
  try {
    await store.loadAuditLogs({
      actor: auditActorFilter.value ?? undefined,
      entityType: auditEntityFilter.value ?? undefined,
    })
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
function onActorChange(value: string | number | null): void {
  store.setActor(typeof value === 'string' && value !== '' ? value : null)
  toast.info(
    store.actorId
      ? `当前身份已切换为 ${store.actor?.name ?? store.actorId}（${userRoleLabel(store.actor?.role ?? '')}）；管理写操作与工作站场景保存将按该身份走后端权限校验`
      : '当前身份已切回默认（种子 admin）；管理写操作与工作站场景保存将按 admin 走后端权限校验',
  )
}

onMounted(() => {
  refreshUsers()
  refreshAudit()
})
</script>

<template>
  <AdminPageContainer title="系统" subtitle="用户、角色、资源级权限与审计；后端必须校验权限">
    <AwPanel title="当前身份" class="p16-identity" data-testid="system-actor">
      <p>
        当前身份：
        <strong>{{ store.actor ? `${store.actor.name}（${userRoleLabel(store.actor.role)}）` : '默认（种子 admin）' }}</strong>
      </p>
      <AwSelect
        :model-value="store.actorId ?? ''"
        :options="[
          { label: '默认（种子 admin）', value: '' },
          ...store.users.map((u) => ({ label: `${u.name}（${userRoleLabel(u.role)}）`, value: u.id })),
        ]"
        placeholder="默认（种子 admin）"
        aria-label="切换当前身份"
        @change="onActorChange"
      />
      <p class="p16-hint">
        权限由后端校验：admin 全部操作、operator 仅写操作（不能删除/归档/管用户）、viewer 只读；
        以 viewer 身份做写操作时后端会返回 403。注意：切换身份后，工作站的场景保存也会按该身份校验，这是权限模型的正常行为。
      </p>
    </AwPanel>

    <div class="p16-toolbar">
      <AwButton variant="primary" data-testid="users-new" @click="openCreate">新建用户</AwButton>
      <AwButton data-testid="users-refresh" :loading="store.loading" @click="refreshUsers">刷新用户</AwButton>
    </div>

    <AwPanel title="用户列表" data-testid="users-panel">
      <AwTable
        :columns="userColumns"
        :data="userRows"
        :loading="store.loading"
        row-key="id"
        empty-text="暂无用户"
        @row-click="(row) => store.selectUser(String(row.id))"
      />
    </AwPanel>

    <AwPanel v-if="store.selectedUser" title="用户详情" data-testid="users-detail">
      <p>名称：{{ store.selectedUser.name }}</p>
      <p>角色：{{ userRoleLabel(store.selectedUser.role) }}</p>
      <p>ID：{{ store.selectedUser.id }}</p>
      <p v-if="store.selectedUser.id === 'admin'" class="p16-hint">种子 admin 用户不可删除、不可降级。</p>
      <div class="p16-actions">
        <AwButton data-testid="users-edit" @click="openEdit">编辑</AwButton>
        <AwButton
          variant="danger"
          data-testid="users-delete"
          :disabled="store.selectedUser.id === 'admin'"
          @click="onDelete"
        >
          删除
        </AwButton>
      </div>
    </AwPanel>

    <AwPanel title="审计日志" data-testid="audit-panel">
      <div class="p16-toolbar">
        <AwSelect
          v-model="auditActorFilter"
          :options="[
            { label: '全部操作人', value: '' },
            ...store.users.map((u) => ({ label: u.name, value: u.id })),
          ]"
          placeholder="全部操作人"
          aria-label="按操作人过滤"
          @change="refreshAudit"
        />
        <AwSelect
          v-model="auditEntityFilter"
          :options="[
            { label: '全部对象类型', value: '' },
            { label: '项目 project', value: 'project' },
            { label: '场景 scenario', value: 'scenario' },
            { label: '资源 resource', value: 'resource' },
            { label: '算法 algorithm', value: 'algorithm' },
            { label: '测试计划 test-plan', value: 'test-plan' },
            { label: '测试任务 test-task', value: 'test-task' },
            { label: '用户 user', value: 'user' },
          ]"
          placeholder="全部对象类型"
          aria-label="按对象类型过滤"
          @change="refreshAudit"
        />
        <AwButton data-testid="audit-refresh" :loading="store.loading" @click="refreshAudit">刷新</AwButton>
        <span class="p16-hint">共 {{ store.auditTotal }} 条</span>
      </div>
      <AwTable
        :columns="auditColumns"
        :data="auditRows"
        :loading="store.loading"
        row-key="id"
        empty-text="暂无审计日志"
      />
    </AwPanel>
    <p v-if="store.error" class="p16-error" data-testid="system-error">{{ store.error }}</p>

    <AwDialog
      v-model="dialogOpen"
      :title="editingId ? '编辑用户' : '新建用户'"
      :confirm-loading="saving"
      @confirm="save"
    >
      <div class="p16-form">
        <label>名称</label>
        <AwInput v-model="formName" placeholder="用户名称" />
        <label>角色（仅 admin 可管理用户）</label>
        <AwSelect
          v-model="formRole"
          :options="[
            { label: '管理员 admin（全部操作）', value: 'admin' },
            { label: '操作员 operator（仅写操作）', value: 'operator' },
            { label: '只读 viewer（只读）', value: 'viewer' },
          ]"
        />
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
.p16-toolbar :deep(.aw-select) { width: 200px; flex: 0 0 auto; }
.p16-toolbar :deep(.aw-input) { width: 240px; flex: 0 1 auto; }
.p16-identity :deep(.aw-select) { width: 320px; max-width: 100%; }
</style>
