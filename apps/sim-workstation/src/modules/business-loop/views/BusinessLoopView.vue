<!-- 业务闭环：需求 -> 用例 -> 任务 -> 缺陷 -> 整改复测 -> 验收签字。 -->
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import {
  AwButton, AwDialog, AwEmpty, AwInput, AwPanel, AwSelect, toast,
} from '../../../shared/components'
import { api } from '../api/index'
import { type AcceptanceRecord, type DefectRecord, type DefectStatus, type RequirementRecord, type RequirementStatus, type RequirementTraceability } from '../contracts/index'
import { type Project } from '../../projects/contracts/index'

const REQ_LABEL: Record<string, string> = {
  draft: '草稿', approved: '已批准', verified: '已验证', rejected: '已驳回',
}
const DEFECT_LABEL: Record<string, string> = {
  open: '待处理', fixing: '整改中', fixed: '已修复', retesting: '复测中',
  closed: '已关闭', wontfix: '不修复',
}
const SEVERITY_LABEL: Record<string, string> = { critical: '致命', major: '严重', minor: '一般' }
const NEXT: Record<string, { status: DefectStatus; label: string }[]> = {
  open: [{ status: 'fixing', label: '开始整改' }, { status: 'wontfix', label: '不修复' }],
  fixing: [{ status: 'fixed', label: '标记修复' }, { status: 'open', label: '退回' }],
  fixed: [{ status: 'retesting', label: '进入复测' }, { status: 'open', label: '退回' }],
  retesting: [{ status: 'closed', label: '复测通过关闭' }, { status: 'open', label: '复测失败退回' }],
  closed: [], wontfix: [],
}

const tab = ref<'requirements' | 'defects' | 'acceptances'>('requirements')
const projects = ref<Project[]>([])
const projectId = ref('')
const requirements = ref<RequirementRecord[]>([])
const defects = ref<DefectRecord[]>([])
const acceptances = ref<AcceptanceRecord[]>([])
const loading = ref(false)
const error = ref('')
const search = ref('')

const projectOptions = computed(() => projects.value.map(p => ({ label: p.name, value: p.id })))
const reqRows = computed(() => requirements.value.filter(r =>
  !search.value.trim() || [r.code ?? '', r.title].join(' ').includes(search.value.trim())))
const defectRows = computed(() => defects.value.filter(d =>
  !search.value.trim() || d.title.includes(search.value.trim())))
const openDefects = computed(() =>
  defects.value.filter(d => !['closed', 'wontfix'].includes(d.status)).length)
const unverified = computed(() =>
  requirements.value.filter(r => r.status !== 'verified').length)

async function refresh(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    if (!projects.value.length) {
      projects.value = (await api.listProjects()).projects
      if (!projectId.value && projects.value.length) projectId.value = projects.value[0].id
    }
    if (!projectId.value) { requirements.value = []; defects.value = []; acceptances.value = []; return }
    const [r, d, a] = await Promise.all([
      api.listRequirements(projectId.value), api.listDefects(projectId.value),
      api.listAcceptances(projectId.value),
    ])
    requirements.value = r.requirements
    defects.value = d.defects
    acceptances.value = a.acceptances
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally { loading.value = false }
}
onMounted(refresh)

// --- 需求弹窗 ---
const reqDialog = ref(false)
const reqEditing = ref<string | null>(null)
const reqForm = ref({ code: '', title: '', description: '', status: 'draft' as RequirementStatus })
function openReqCreate(): void {
  reqEditing.value = null
  reqForm.value = { code: '', title: '', description: '', status: 'draft' }
  reqDialog.value = true
}
function openReqEdit(r: RequirementRecord): void {
  reqEditing.value = r.id
  reqForm.value = { code: r.code ?? '', title: r.title, description: r.description, status: r.status }
  reqDialog.value = true
}
async function saveReq(): Promise<void> {
  try {
    if (reqEditing.value) await api.updateRequirement(reqEditing.value, { ...reqForm.value })
    else await api.createRequirement({ projectId: projectId.value, ...reqForm.value })
    reqDialog.value = false
    toast.success('需求已保存')
    await refresh()
  } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
}
async function removeReq(r: RequirementRecord): Promise<void> {
  try { await api.deleteRequirement(r.id); toast.success('需求已删除'); await refresh() }
  catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
}

// --- 追溯弹窗 ---
const traceDialog = ref(false)
const trace = ref<RequirementTraceability | null>(null)
async function openTrace(r: RequirementRecord): Promise<void> {
  try {
    trace.value = await api.requirementTraceability(r.id)
    traceDialog.value = true
  } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
}

// --- 缺陷弹窗与流转 ---
const defectDialog = ref(false)
const defectForm = ref({ title: '', description: '', severity: 'major' as DefectRecord['severity'], owner: '', requirementId: '' })
function openDefectCreate(): void {
  defectForm.value = { title: '', description: '', severity: 'major', owner: '', requirementId: '' }
  defectDialog.value = true
}
async function saveDefect(): Promise<void> {
  try {
    await api.createDefect({
      projectId: projectId.value, title: defectForm.value.title,
      description: defectForm.value.description, severity: defectForm.value.severity,
      owner: defectForm.value.owner || undefined,
      requirementIds: defectForm.value.requirementId ? [defectForm.value.requirementId] : [],
    })
    defectDialog.value = false
    toast.success('缺陷已登记')
    await refresh()
  } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
}
const transitionDialog = ref(false)
const transitionTarget = ref<{ defect: DefectRecord; status: DefectStatus; label: string } | null>(null)
const transitionForm = ref({ remediation: '', owner: '', reason: '' })
function openTransition(defect: DefectRecord, status: DefectStatus, label: string): void {
  transitionTarget.value = { defect, status, label }
  transitionForm.value = {
    remediation: defect.remediation ?? '', owner: defect.owner ?? '', reason: defect.reason ?? '',
  }
  transitionDialog.value = true
}
async function saveTransition(): Promise<void> {
  const t = transitionTarget.value
  if (!t) return
  try {
    await api.updateDefect(t.defect.id, {
      status: t.status,
      remediation: transitionForm.value.remediation || undefined,
      owner: transitionForm.value.owner || undefined,
      reason: transitionForm.value.reason || undefined,
      retestVerdict: t.status === 'closed' ? 'passed'
        : t.defect.status === 'retesting' && t.status === 'open' ? 'failed' : undefined,
    })
    transitionDialog.value = false
    toast.success(`缺陷已${t.label}`)
    await refresh()
  } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
}

// --- 验收弹窗 ---
const accDialog = ref(false)
const accForm = ref({ name: '项目验收', signer: '', note: '' })
async function saveAcceptance(): Promise<void> {
  try {
    await api.createAcceptance({ projectId: projectId.value, ...accForm.value })
    accDialog.value = false
    toast.success('验收已签字')
    await refresh()
  } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
}
</script>

<template>
  <AdminPageContainer title="闭环验收" subtitle="需求 → 用例 → 任务 → 缺陷 → 整改复测 → 验收签字">
    <div class="bl-toolbar">
      <AwSelect v-model="projectId" :options="projectOptions" placeholder="选择项目"
        aria-label="选择项目" data-testid="bl-project" @change="refresh" />
      <div class="bl-tabs" role="tablist">
        <button type="button" :class="{ active: tab === 'requirements' }"
          data-testid="bl-tab-requirements" @click="tab = 'requirements'">需求 {{ requirements.length }}</button>
        <button type="button" :class="{ active: tab === 'defects' }"
          data-testid="bl-tab-defects" @click="tab = 'defects'">缺陷 {{ defects.length }}（未关闭 {{ openDefects }}）</button>
        <button type="button" :class="{ active: tab === 'acceptances' }"
          data-testid="bl-tab-acceptances" @click="tab = 'acceptances'">验收 {{ acceptances.length }}</button>
      </div>
      <AwInput v-model="search" placeholder="搜索" aria-label="搜索" data-testid="bl-search" />
      <AwButton v-if="tab === 'requirements'" variant="primary" data-testid="bl-new-req" @click="openReqCreate">新建需求</AwButton>
      <AwButton v-if="tab === 'defects'" variant="primary" data-testid="bl-new-defect" @click="openDefectCreate">登记缺陷</AwButton>
      <AwButton v-if="tab === 'acceptances'" variant="primary" data-testid="bl-new-acc" @click="accDialog = true">验收签字</AwButton>
      <AwButton :loading="loading" data-testid="bl-refresh" @click="refresh">刷新</AwButton>
    </div>

    <p v-if="error" class="bl-error" data-testid="bl-error">{{ error }}
      <AwButton :loading="loading" @click="refresh">重试</AwButton></p>
    <p v-if="!projects.length && !loading" class="bl-hint">暂无项目，先到「项目」页新建项目。</p>

    <AwPanel v-if="tab === 'requirements'" title="需求列表">
      <p class="bl-hint">未验证 {{ unverified }} 条；验收签字要求全部需求已验证且无未关闭缺陷。点击「追溯」看用例、任务与缺陷链。</p>
      <AwEmpty v-if="!loading && !reqRows.length" description="暂无需求" />
      <div v-else class="bl-table-wrap"><table class="bl-table" data-testid="bl-req-table">
        <thead><tr><th>编码</th><th>标题</th><th>状态</th><th>版本</th><th>更新时间</th><th>操作</th></tr></thead>
        <tbody><tr v-for="r in reqRows" :key="r.id" data-testid="bl-req-row">
          <td>{{ r.code || '—' }}</td><td>{{ r.title }}</td>
          <td><span class="bl-tag">{{ REQ_LABEL[r.status] ?? r.status }}</span></td>
          <td>v{{ r.version }}</td><td>{{ r.updatedAt }}</td>
          <td class="bl-actions">
            <button type="button" class="bl-link" @click="openTrace(r)">追溯</button>
            <button type="button" class="bl-link" @click="openReqEdit(r)">编辑</button>
            <button type="button" class="bl-link" @click="removeReq(r)">删除</button>
          </td></tr></tbody>
      </table></div>
    </AwPanel>

    <AwPanel v-if="tab === 'defects'" title="缺陷列表">
      <p class="bl-hint">流转：待处理 → 整改中 → 已修复 → 复测中 → 已关闭；关闭须复测通过，不修复须填原因。</p>
      <AwEmpty v-if="!loading && !defectRows.length" description="暂无缺陷" />
      <div v-else class="bl-table-wrap"><table class="bl-table" data-testid="bl-defect-table">
        <thead><tr><th>标题</th><th>等级</th><th>状态</th><th>责任人</th><th>整改措施</th><th>复测结论</th><th>操作</th></tr></thead>
        <tbody><tr v-for="d in defectRows" :key="d.id" data-testid="bl-defect-row">
          <td>{{ d.title }}</td><td>{{ SEVERITY_LABEL[d.severity] ?? d.severity }}</td>
          <td><span class="bl-tag">{{ DEFECT_LABEL[d.status] ?? d.status }}</span></td>
          <td>{{ d.owner || '—' }}</td><td>{{ d.remediation || '—' }}</td>
          <td>{{ d.retestVerdict === 'passed' ? '通过' : d.retestVerdict === 'failed' ? '失败' : '—' }}</td>
          <td class="bl-actions">
            <button v-for="n in NEXT[d.status] ?? []" :key="n.status" type="button" class="bl-link"
              @click="openTransition(d, n.status, n.label)">{{ n.label }}</button>
          </td></tr></tbody>
      </table></div>
    </AwPanel>

    <AwPanel v-if="tab === 'acceptances'" title="验收记录">
      <p class="bl-hint">门禁：项目有需求、全部已验证、无未关闭缺陷，签字人才可签字。</p>
      <AwEmpty v-if="!loading && !acceptances.length" description="暂无验收记录" />
      <div v-else class="bl-table-wrap"><table class="bl-table" data-testid="bl-acc-table">
        <thead><tr><th>名称</th><th>签字人</th><th>状态</th><th>需求数</th><th>缺陷数</th><th>签字时间</th></tr></thead>
        <tbody><tr v-for="a in acceptances" :key="a.id" data-testid="bl-acc-row">
          <td>{{ a.name }}</td><td>{{ a.signer }}</td><td>已签字</td>
          <td>{{ a.requirementIds.length }}</td><td>{{ a.defectIds.length }}</td><td>{{ a.signedAt }}</td>
        </tr></tbody>
      </table></div>
    </AwPanel>

    <AwDialog v-model="reqDialog" :title="reqEditing ? '编辑需求' : '新建需求'" @confirm="saveReq">
      <div class="bl-form">
        <label>编码（项目内唯一，可选）</label><AwInput v-model="reqForm.code" placeholder="如 REQ-001" />
        <label>标题</label><AwInput v-model="reqForm.title" placeholder="需求标题" />
        <label>描述</label><AwInput v-model="reqForm.description" placeholder="需求描述（可选）" />
        <label>状态</label>
        <AwSelect v-model="reqForm.status" :options="Object.entries(REQ_LABEL).map(([value, label]) => ({ value, label }))" />
      </div>
    </AwDialog>

    <AwDialog v-model="traceDialog" title="需求追溯" data-testid="bl-trace-dialog">
      <div v-if="trace" class="bl-form">
        <p><strong>{{ trace.requirement.code || '' }} {{ trace.requirement.title }}</strong>
          （{{ REQ_LABEL[trace.requirement.status] }}）</p>
        <p class="bl-hint">关联用例 {{ trace.cases.length }} · 任务 {{ trace.tasks.length }} · 缺陷 {{ trace.defects.length }}</p>
        <p v-for="c in trace.cases" :key="c.caseId" class="bl-line">
          用例：{{ c.caseName || c.caseId }}（计划 v{{ c.planVersion }}）期望 {{ JSON.stringify(c.expected) }}</p>
        <p v-for="t in trace.tasks" :key="t.id" class="bl-line">
          任务：{{ t.name || t.id }}（{{ t.status || '—' }}）运行 {{ t.runIds.length }} 次</p>
        <p v-for="d in trace.defects" :key="d.id" class="bl-line">
          缺陷：{{ d.title }}（{{ SEVERITY_LABEL[d.severity] ?? d.severity }} / {{ DEFECT_LABEL[d.status] ?? d.status }}）</p>
        <AwEmpty v-if="!trace.cases.length && !trace.tasks.length && !trace.defects.length"
          description="尚无关联用例、任务或缺陷" />
      </div>
    </AwDialog>

    <AwDialog v-model="defectDialog" title="登记缺陷" @confirm="saveDefect">
      <div class="bl-form">
        <label>标题</label><AwInput v-model="defectForm.title" placeholder="缺陷标题" />
        <label>描述</label><AwInput v-model="defectForm.description" placeholder="缺陷描述（可选）" />
        <label>等级</label>
        <AwSelect v-model="defectForm.severity" :options="Object.entries(SEVERITY_LABEL).map(([value, label]) => ({ value, label }))" />
        <label>责任人</label><AwInput v-model="defectForm.owner" placeholder="责任人（可选）" />
        <label>关联需求</label>
        <AwSelect v-model="defectForm.requirementId"
          :options="[{ label: '不关联', value: '' }, ...requirements.map(r => ({ label: `${r.code ?? ''} ${r.title}`, value: r.id }))]" />
      </div>
    </AwDialog>

    <AwDialog v-model="transitionDialog" :title="transitionTarget?.label ?? '缺陷流转'" @confirm="saveTransition">
      <div class="bl-form">
        <p v-if="transitionTarget">{{ transitionTarget.defect.title }}：
          {{ DEFECT_LABEL[transitionTarget.defect.status] }} → {{ DEFECT_LABEL[transitionTarget.status] }}</p>
        <label>责任人</label><AwInput v-model="transitionForm.owner" placeholder="责任人" />
        <label>整改措施</label><AwInput v-model="transitionForm.remediation" placeholder="整改措施" />
        <label v-if="transitionTarget?.status === 'wontfix'">不修复原因（必填）</label>
        <AwInput v-if="transitionTarget?.status === 'wontfix'" v-model="transitionForm.reason" placeholder="原因" />
      </div>
    </AwDialog>

    <AwDialog v-model="accDialog" title="验收签字" @confirm="saveAcceptance">
      <div class="bl-form">
        <p class="bl-hint">未验证需求 {{ unverified }} 条，未关闭缺陷 {{ openDefects }} 个；门禁未过将拒绝签字并说明原因。</p>
        <label>验收名称</label><AwInput v-model="accForm.name" />
        <label>签字人（必填）</label><AwInput v-model="accForm.signer" placeholder="签字人姓名" />
        <label>备注</label><AwInput v-model="accForm.note" placeholder="备注（可选）" />
      </div>
    </AwDialog>
  </AdminPageContainer>
</template>

<style scoped>
.bl-toolbar { display: flex; gap: var(--aw-space-md); align-items: center; flex-wrap: wrap; margin-bottom: var(--aw-space-md); }
.bl-tabs { display: flex; gap: 4px; }
.bl-tabs button { background: none; border: 1px solid var(--aw-color-border); border-radius: 6px; padding: 6px 14px; cursor: pointer; font: inherit; color: var(--aw-color-text-secondary); }
.bl-tabs button.active { color: var(--aw-color-text-primary, inherit); border-color: var(--aw-color-info); font-weight: 600; }
.bl-form { display: flex; flex-direction: column; gap: var(--aw-space-sm); }
.bl-form label { color: var(--aw-color-text-secondary); font-size: var(--aw-font-size-md); }
.bl-error { color: var(--aw-color-danger); }
.bl-hint { color: var(--aw-color-text-secondary); font-size: var(--aw-font-size-sm); }
.bl-line { border-bottom: 1px dashed var(--aw-color-border); padding-bottom: 6px; margin: 0; font-size: 12.5px; }
.bl-table-wrap { overflow-x: auto; }
.bl-table { width: 100%; border-collapse: collapse; text-align: left; font-size: 12.5px; }
.bl-table th { color: var(--aw-color-text-secondary); background: var(--aw-color-panel-secondary); font-weight: 500; white-space: nowrap; }
.bl-table th, .bl-table td { padding: 8px 12px; border-bottom: 1px solid var(--aw-color-border); vertical-align: middle; }
.bl-actions { white-space: nowrap; }
.bl-tag { border: 1px solid var(--aw-color-border); border-radius: 3px; padding: 2px 8px; font-size: 11px; }
.bl-link { background: none; border: 0; padding: 0; margin-right: 12px; color: var(--aw-color-info); cursor: pointer; font: inherit; }
.bl-toolbar :deep(.aw-select) { width: 220px; flex: 0 0 auto; }
.bl-toolbar :deep(.aw-input) { width: 200px; flex: 0 1 auto; }
</style>
