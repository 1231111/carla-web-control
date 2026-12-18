<!-- src/modules/system/views/SystemView.vue — P16 管理业务：系统真实页。
  用户、角色、审计；当前身份切换器（Pinia store 存 actorId，api.ts 的 setApiActor
  在 request() 里带上 X-AW-User 头，正式运行还需服务端核验凭据）。
  注意：切换身份后，工作站的场景保存也会按该身份校验——这是权限模型的正常行为。 -->
<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import {
  AwButton, AwDialog, AwEmpty, AwInput, AwPanel, AwSelect, AwTable,
  confirmDialog, toast,
} from '../../../shared/components'
import { useSystemStore, userRoleLabel } from '../stores/system'
import { api, type UserRole } from '../../../api'
import type { TableColumnItem } from '../../../shared/components'

const store = useSystemStore()

const userSearch = ref('')
const userRoleFilter = ref<string | null>(null)
const userRows = computed(() => {
  const q = userSearch.value.trim().toLocaleLowerCase()
  return store.users.filter((u) => (!userRoleFilter.value || u.role === userRoleFilter.value)
    && (!q || [u.name, u.id, userRoleLabel(u.role)].some((v) => v.toLocaleLowerCase().includes(q))))
})
const canManageUsers = computed(() => store.actor?.role === 'admin')
const credentialDraft = ref('')
watch(() => store.actorId, () => { credentialDraft.value = '' }, { flush: 'sync' })
function applyCredential(): void {
  try {
    if (!store.actor) throw new Error('请先选择当前身份。')
    api.setRunCredential(credentialDraft.value)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : '运行凭据暂存失败。')
  } finally {
    credentialDraft.value = ''
  }
}
function clearCredential(): void {
  credentialDraft.value = ''
  api.clearRunCredential()
}

const auditColumns: TableColumnItem[] = [
  { prop: 'createdAt', label: '时间', width: 200 },
  { prop: 'actorName', label: '操作人', width: 120 },
  { prop: 'action', label: '动作', width: 130 },
  { prop: 'entityType', label: '对象类型', width: 120 },
  { prop: 'entityId', label: '对象 ID' },
  { prop: 'detail', label: '详情' },
]
const auditActorFilter = ref<string | null>(null)
const auditEntityFilter = ref<string | null>(null)
const auditSearch = ref('')
const auditRows = computed(() => {
  const q = auditSearch.value.trim().toLocaleLowerCase()
  return store.auditLogs
    .filter((e) => !q || [e.actorName, e.action, e.entityType, e.entityId, e.detail ?? '']
      .some((v) => v.toLocaleLowerCase().includes(q)))
    .map((e) => ({
      id: e.id, createdAt: e.createdAt, actorName: e.actorName, action: e.action,
      entityType: e.entityType, entityId: e.entityId, detail: e.detail,
    }))
})
const auditFiltering = computed(() => !!auditSearch.value.trim()
  || !!auditActorFilter.value || !!auditEntityFilter.value)
function clearAuditFilters(): void {
  auditSearch.value = ''
  auditActorFilter.value = null
  auditEntityFilter.value = null
  void refreshAudit()
}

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
function openEdit(target?: typeof store.selectedUser): void {
  const u = target ?? store.selectedUser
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
async function onDelete(target?: typeof store.selectedUser): Promise<void> {
  const u = target ?? store.selectedUser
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
      : '已取消选择身份并清除运行凭据。',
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
        <strong>{{ store.actor ? `${store.actor.name}（${userRoleLabel(store.actor.role)}）` : '未选择' }}</strong>
      </p>
      <AwSelect
        :model-value="store.actorId ?? ''"
        :options="[
          { label: '未选择身份', value: '' },
          ...store.users.map((u) => ({ label: `${u.name}（${userRoleLabel(u.role)}） · ${u.id}`, value: u.id })),
        ]"
        placeholder="请选择用户身份"
        aria-label="切换当前身份"
        @change="onActorChange"
      />
      <p class="p16-hint">
        切换身份后，工作站的场景保存也会按该身份校验，管理写操作同样走后端权限校验（无权限返回 403）。
      </p>
      <p v-if="!canManageUsers" class="p16-hint" data-testid="system-no-manage">
        用户管理操作已禁用。原“切回默认（种子 admin）”已停用，请从列表明确选择管理员或联系管理员。
      </p>
      <div class="p16-toolbar">
        <AwInput
          v-model="credentialDraft" type="password" autocomplete="off" :disabled="!store.actor"
          aria-label="运行凭据" placeholder="输入当前用户的运行凭据" @enter="applyCredential"
        />
        <AwButton data-testid="run-credential-apply" :disabled="!store.actor || !credentialDraft" @click="applyCredential">
          暂存运行凭据
        </AwButton>
        <AwButton data-testid="run-credential-clear" :disabled="!api.hasRunCredential && !credentialDraft" @click="clearCredential">
          清除凭据
        </AwButton>
        <span role="status">{{ api.hasRunCredential ? '已暂存，待服务端核验' : '未提供运行凭据' }}</span>
      </div>
      <p class="p16-hint">
        运行凭据仅保存在当前标签页内存中，刷新或切换身份即清除。正式运行由服务端逐次校验，管理员最高具备操作员权限。
      </p>
    </AwPanel>

    <div class="p16-toolbar">
      <AwInput v-model="userSearch" placeholder="搜索名称、ID 或角色" aria-label="搜索用户" data-testid="users-search" />
      <AwSelect
        v-model="userRoleFilter"
        :options="[
          { label: '全部角色', value: '' },
          { label: '管理员', value: 'admin' },
          { label: '操作员', value: 'operator' },
          { label: '只读', value: 'viewer' },
        ]"
        placeholder="全部角色"
        aria-label="按角色过滤"
      />
      <AwButton variant="primary" data-testid="users-new" :disabled="!canManageUsers" @click="openCreate">新建用户</AwButton>
      <AwButton data-testid="users-refresh" :loading="store.loading" @click="refreshUsers">刷新用户</AwButton>
    </div>

    <AwPanel title="用户列表" data-testid="users-panel">
      <p class="p16-hint" role="status">显示 {{ userRows.length }} / {{ store.users.length }} 个用户，点击行查看详情。</p>
      <template v-if="!store.loading && !userRows.length && store.users.length">
        <AwEmpty description="没有符合搜索或角色筛选的用户" />
        <div class="empty-next"><AwButton data-testid="users-clear-filters" @click="userSearch = ''; userRoleFilter = null">清除搜索与筛选</AwButton></div>
      </template>
      <template v-else-if="!store.loading && !userRows.length">
        <AwEmpty description="暂无用户" />
        <div class="empty-next"><span class="p16-hint">下一步：新建用户并分配角色，或点「刷新用户」重新读取。</span>
          <AwButton variant="primary" :disabled="!canManageUsers" @click="openCreate">新建用户</AwButton></div>
      </template>
      <div v-else class="p16-table-wrap">
        <table class="p16-table" data-testid="users-table">
          <thead><tr><th scope="col">名称</th><th scope="col">角色</th><th scope="col">ID</th><th scope="col">操作</th></tr></thead>
          <tbody>
            <tr v-for="u in userRows" :key="u.id" data-testid="user-row" :class="{ selected: store.selectedUserId === u.id }" @click="store.selectUser(u.id)">
              <td>{{ u.name }}<span v-if="store.actorId === u.id" class="p16-hint">（当前身份）</span></td>
              <td>{{ userRoleLabel(u.role) }}</td>
              <td>{{ u.id }}</td>
              <td class="p16-row-actions" @click.stop>
                <button type="button" class="p16-link-button" :disabled="store.actorId === u.id" @click="onActorChange(u.id)">设为当前身份</button>
                <button type="button" class="p16-link-button" :disabled="!canManageUsers" @click="openEdit(u)">编辑</button>
                <button type="button" class="p16-link-button danger" :disabled="!canManageUsers || u.id === 'admin'" @click="onDelete(u)">删除</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </AwPanel>

    <AwPanel v-if="store.selectedUser" title="用户详情" data-testid="users-detail">
      <p>名称：{{ store.selectedUser.name }}</p>
      <p>角色：{{ userRoleLabel(store.selectedUser.role) }}</p>
      <p>ID：{{ store.selectedUser.id }}</p>
      <p v-if="store.selectedUser.id === 'admin'" class="p16-hint">种子 admin 用户不可删除、不可降级。</p>
      <div class="p16-actions">
        <AwButton data-testid="users-set-actor" :disabled="store.actorId === store.selectedUser.id" @click="onActorChange(store.selectedUser.id)">设为当前身份</AwButton>
        <AwButton data-testid="users-edit" :disabled="!canManageUsers" @click="openEdit()">编辑</AwButton>
        <AwButton
          variant="danger"
          data-testid="users-delete"
          :disabled="!canManageUsers || store.selectedUser.id === 'admin'"
          @click="onDelete()"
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
        <AwInput v-model="auditSearch" placeholder="搜索动作、对象 ID 或详情" aria-label="搜索审计日志" data-testid="audit-search" />
        <AwButton data-testid="audit-refresh" :loading="store.loading" @click="refreshAudit">刷新</AwButton>
        <span class="p16-hint">显示 {{ auditRows.length }} 条（服务端共 {{ store.auditTotal }} 条，关键词只过滤已加载记录）</span>
      </div>
      <template v-if="!store.loading && !auditRows.length && auditFiltering">
        <AwEmpty description="没有符合筛选条件的审计日志" />
        <div class="empty-next"><AwButton data-testid="audit-clear-filters" @click="clearAuditFilters">清除筛选</AwButton></div>
      </template>
      <template v-else-if="!store.loading && !auditRows.length">
        <AwEmpty description="暂无审计日志" />
        <div class="empty-next"><span class="p16-hint">下一步：做一次管理写操作（如新建项目）后点「刷新」，记录会出现在这里。</span></div>
      </template>
      <AwTable
        v-else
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
.p16-table-wrap { overflow-x: auto; }
.p16-table { width: 100%; border-collapse: collapse; text-align: left; font-size: 12.5px; }
.p16-table th { color: var(--aw-color-text-secondary); background: var(--aw-color-panel-secondary); font-weight: 500; white-space: nowrap; }
.p16-table th, .p16-table td { padding: 8px 12px; border-bottom: 1px solid var(--aw-color-border); vertical-align: middle; }
.p16-table tbody tr { cursor: pointer; }
.p16-table tbody tr:hover, .p16-table tbody tr.selected { background: var(--aw-color-panel-secondary); }
.p16-row-actions { white-space: nowrap; }
.p16-link-button { background: none; border: 0; padding: 0; margin-right: 12px; color: var(--aw-color-info); cursor: pointer; font: inherit; }
.p16-link-button.danger { color: var(--aw-color-danger); }
.p16-link-button:disabled { color: var(--aw-color-text-secondary); cursor: not-allowed; }
.empty-next { display: flex; gap: var(--aw-space-md); align-items: center; justify-content: center; flex-wrap: wrap; padding-bottom: var(--aw-space-md); }
</style>
