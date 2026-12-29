<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { api } from '../api/index'
import { capabilityLabels, type CapabilityRegistry } from '../models/capabilityRegistry'
import CapabilityEvidence from './CapabilityEvidence.vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import { pageDestination } from '../../../app/layout/nav'
import { AwButton, AwEmpty, AwInput, AwPanel, AwSelect, AwStatusTag } from '../../../shared/components'
import type { StatusKind } from '../../../shared/components'
import {
  REQUIREMENT_GROUP_LABELS, REQUIREMENT_KIND_LABELS, REQUIREMENT_STATUS_LABELS,
  TENDER_REQUIREMENTS, TENDER_SOURCE,
} from '../models/catalog'
import type { RequirementGroup, RequirementKind, RequirementStatus, TenderRequirement } from '../models/catalog'
import { filterTenderRequirements } from '../models/filter'

const search = ref('')
const registry = shallowRef<CapabilityRegistry>()
const pending = ref(false)
const failure = ref('')
const lifetime = new AbortController()
onBeforeUnmount(() => lifetime.abort())
async function readRegistry() {
  if (pending.value) return
  pending.value = true
  failure.value = ''
  registry.value = undefined
  try { registry.value = await api.capabilityRegistry(lifetime.signal) }
  catch (err) { failure.value = err instanceof Error ? err.message : '能力注册表暂不可用' }
  finally { pending.value = false }
}
const group = ref<RequirementGroup | '' | null>('')
const kind = ref<RequirementKind | '' | null>('')
const status = ref<RequirementStatus | '' | null>('')
const criticalOnly = ref(false)
const expandedId = ref<string | null>(null)
const liveEntry = computed(() => registry.value?.capabilities.find(row => 'T-' + row.id === expandedId.value))
const groupOptions = Object.entries(REQUIREMENT_GROUP_LABELS).map(([value, label]) => ({ value, label }))
const kindOptions = Object.entries(REQUIREMENT_KIND_LABELS).map(([value, label]) => ({ value, label }))
const statusOptions = Object.entries(REQUIREMENT_STATUS_LABELS).map(([value, label]) => ({ value, label }))
const visible = computed(() => filterTenderRequirements(TENDER_REQUIREMENTS, {
  search: search.value, group: group.value, kind: kind.value, status: status.value, criticalOnly: criticalOnly.value,
}))
const requirementCount = TENDER_REQUIREMENTS.filter((item) => item.recordType === 'requirement').length
const contextCount = TENDER_REQUIREMENTS.length - requirementCount
const hardwareCount = TENDER_REQUIREMENTS.filter((item) => item.kind === 'hardware').length
const criticalCount = TENDER_REQUIREMENTS.filter((item) => item.critical && item.recordType === 'requirement').length

function tone(item: TenderRequirement): StatusKind {
  if (item.status === 'real') return 'success'
  if (item.status === 'partial') return 'warning'
  return 'info'
}

function toggle(id: string): void {
  expandedId.value = expandedId.value === id ? null : id
}

function clearFilters(): void {
  search.value = ''; group.value = ''; kind.value = ''; status.value = ''; criticalOnly.value = false
}
</script>

<template>
  <AdminPageContainer title="能力注册表" subtitle="技术需求追踪与报告证据映射">
    <div class="requirements-page" data-testid="tender-requirements-view">
      <AwPanel title="服务能力与验收限制">
        <div class="registry-actions">
          <AwButton variant="primary" data-testid="read-capabilities" :loading="pending" @click="readRegistry">
            {{ registry ? '重新读取当前能力' : '读取当前能力' }}
          </AwButton>
          <RouterLink to="/reports" class="page-link">查看测评报告 →</RouterLink>
          <RouterLink to="/data-center" class="page-link">查看证据档案 →</RouterLink>
        </div>
        <p v-if="!registry && !pending && !failure" class="muted" data-testid="registry-not-read">
          尚未读取服务端能力注册表，下方清单是历史审查记录，不代表当前服务状态。下一步：点「读取当前能力」核对当前版本与限制。
        </p>
        <p v-if="failure" role="alert" data-testid="registry-failure">
          {{ failure }}。下一步：确认平台后端已启动后点「读取当前能力」重试；读取成功前不要把下方历史审查当作当前能力。
        </p>
        <CapabilityEvidence v-if="registry" :registry="registry" />
      </AwPanel>
      <AwPanel title="原文与审查依据">
        <p class="notice" data-testid="requirements-boundary">
          本页登记招标条款、实现状态与验收证据。运行测评结果请在测评报告查看。
        </p>
        <p class="source-name">{{ TENDER_SOURCE.fileName }}</p>
        <details class="source-details">
          <summary>查看来源校验与审查口径</summary>
          <dl>
            <dt>模块口径</dt><dd data-testid="tender-module-mapping">招标五模块响应口径保留在本页：虚拟仿真环境、AI 算法接入与闭环控制对应仿真工作站及资源库算法模型页签，场景管理对应场景库/场景编辑，系统管理对应左侧「系统」组。产品菜单按测试流程组织，不改变条款归属与验收证据。</dd>
            <dt>来源</dt><dd>{{ TENDER_SOURCE.chapter }} · OOXML 段落/表格编号 Bxxxx</dd>
            <dt>SHA256</dt><dd class="hash" data-testid="tender-source-sha">{{ TENDER_SOURCE.sha256 }}</dd>
            <dt>审查日期</dt><dd>{{ TENDER_SOURCE.reviewedAt }}</dd>
            <dt>能力标记</dt><dd>{{ TENDER_SOURCE.reviewBasis }}。能力状态不会因打开本页自动改变。</dd>
          </dl>
        </details>
        <p class="counts" data-testid="requirements-counts">
          {{ requirementCount }} 条要求 · {{ contextCount }} 条背景说明 · {{ hardwareCount }} 条硬件记录 · {{ criticalCount }} 条继承或直接标注 ★ 的要求
        </p>
        <p class="muted">硬件配置与现场性能单独列出；缺少真实设备、模型输出或完整数据时保持“未接入”或“待实测”。</p>
      </AwPanel>

      <section class="filters" aria-label="筛选招标技术需求">
        <AwInput v-model="search" placeholder="搜索条款、原文、指标或来源编号" aria-label="搜索技术需求" data-testid="requirements-search" />
        <AwSelect v-model="group" :options="groupOptions" placeholder="全部功能模块" aria-label="按功能模块筛选" data-testid="requirements-group" />
        <AwSelect v-model="kind" :options="kindOptions" placeholder="软件、硬件与交付" aria-label="按要求类别筛选" data-testid="requirements-kind" />
        <AwSelect v-model="status" :options="statusOptions" placeholder="全部能力状态" aria-label="按能力状态筛选" data-testid="requirements-status" />
        <label class="critical-filter"><input v-model="criticalOnly" type="checkbox" data-testid="requirements-critical" />仅查看 ★ 条款</label>
        <AwButton @click="clearFilters" data-testid="requirements-reset">重置</AwButton>
      </section>

      <AwPanel title="原文清单与历史审查记录">
        <p class="muted" role="status" aria-live="polite" data-testid="requirements-visible-count">显示 {{ visible.length }} / {{ TENDER_REQUIREMENTS.length }} 条原文记录</p>
        <template v-if="visible.length === 0">
        <AwEmpty description="没有符合筛选条件的技术条款" />
        <div class="empty-next"><AwButton data-testid="requirements-empty-reset" @click="clearFilters">清除搜索与筛选</AwButton></div>
      </template>
        <div v-else class="requirements-table-wrap">
          <table class="requirements-table" data-testid="requirements-table">
            <caption>招标技术条款与功能边界，展开条款可查看原文与验收依赖</caption>
            <thead><tr><th scope="col">条款 / 来源</th><th scope="col">技术要求</th><th scope="col">功能模块</th><th scope="col">历史审查</th><th scope="col">功能入口</th><th scope="col">原文</th></tr></thead>
            <tbody>
              <template v-for="item in visible" :key="item.id">
                <tr :data-requirement="item.id">
                  <td class="source-cell"><strong>{{ item.critical ? '★ ' : '' }}{{ item.section }}</strong><small>{{ item.sourceBlock }}</small></td>
                  <td class="title-cell">{{ item.title }}<span v-if="item.recordType === 'context'" class="context-label">背景说明</span><span v-if="item.kind === 'hardware'" class="context-label">硬件</span></td>
                  <td>{{ REQUIREMENT_GROUP_LABELS[item.group] }}</td>
                  <td><AwStatusTag :status="tone(item)" :label="REQUIREMENT_STATUS_LABELS[item.status]" /></td>
                  <td><RouterLink :to="pageDestination(item.pagePath)" class="page-link">{{ item.pageLabel }}</RouterLink></td>
                  <td><button class="detail-toggle" type="button" :aria-expanded="expandedId === item.id" :aria-controls="`detail-${item.id}`" @click="toggle(item.id)">{{ expandedId === item.id ? '收起' : '查看' }}</button></td>
                </tr>
                <tr v-if="expandedId === item.id" :id="`detail-${item.id}`" class="detail-row">
                  <td colspan="6">
                    <div class="requirement-detail">
                      <h2>{{ item.sectionTitle }} · {{ item.title }}</h2>
                      <p class="detail-label">招标原文 · {{ item.sourceBlock }}</p>
                      <blockquote>{{ item.quote }}</blockquote>
                      <p v-if="item.critical" class="critical-note">★ 来源 {{ item.criticalSourceBlock }}{{ item.criticalSourceBlock === item.sourceBlock ? '：原条款直接标注。' : '：继承所属章节的重要条款标记。' }}</p>
                      <p class="detail-label">{{ TENDER_SOURCE.reviewedAt }} 审查记录</p>
                      <p data-testid="requirement-evidence">{{ item.evidenceBoundary }}</p>
                      <template v-if="liveEntry">
                        <p class="detail-label">当前服务 · {{ registry?.version }} · {{ capabilityLabels[liveEntry.status] }}</p>
                        <p>{{ liveEntry.engineApplication }} · {{ liveEntry.readback }}</p>
                        <p>{{ liveEntry.limitations.join('、') }}</p>
                      </template>
                      <p class="detail-links">
                        <RouterLink :to="pageDestination(item.pagePath)" class="page-link">进入{{ item.pageLabel }} →</RouterLink>
                        <RouterLink to="/reports" class="page-link" data-testid="requirement-report-link">查看测评报告 →</RouterLink>
                        <RouterLink to="/data-center" class="page-link" data-testid="requirement-evidence-link">查看证据档案 →</RouterLink>
                      </p>
                      <p v-if="!liveEntry" class="muted">当前服务能力未读取或该条款无映射，上面是历史审查记录；点页面上方「读取当前能力」后可在此并列核对。</p>
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </AwPanel>
    </div>
  </AdminPageContainer>
</template>

<style scoped>
.requirements-page { display: flex; flex-direction: column; gap: var(--aw-space-lg); min-width: 0; }
.registry-actions { display: flex; gap: var(--aw-space-md); align-items: center; flex-wrap: wrap; }
.detail-links { display: flex; gap: var(--aw-space-md); flex-wrap: wrap; }
[role=alert] { color: var(--aw-color-warning); line-height: 1.6; }
.notice { margin: 0 0 var(--aw-space-md); line-height: 1.7; color: var(--aw-color-text-primary); }
.source-name, .muted, .source-details { color: var(--aw-color-text-secondary); line-height: 1.6; font-size: var(--aw-font-size-sm); }
.source-name { margin: 0 0 var(--aw-space-sm); overflow-wrap: anywhere; }
.source-details summary { cursor: pointer; color: var(--aw-color-primary); }
.source-details dl { display: grid; grid-template-columns: 76px minmax(0, 1fr); gap: var(--aw-space-sm); }
.source-details dd { margin: 0; overflow-wrap: anywhere; }
.hash { font-family: monospace; font-size: 12px; }
.counts { margin: var(--aw-space-md) 0 var(--aw-space-xs); color: var(--aw-color-text-primary); font-variant-numeric: tabular-nums; line-height: 1.6; }
.muted { margin: var(--aw-space-xs) 0; }
.filters { display: grid; grid-template-columns: minmax(260px, 2fr) repeat(3, minmax(145px, 1fr)) auto auto; align-items: center; gap: var(--aw-space-sm); }
.critical-filter { display: flex; align-items: center; gap: var(--aw-space-xs); white-space: nowrap; font-size: var(--aw-font-size-sm); }
.critical-filter input { accent-color: var(--aw-color-primary); }
.requirements-table-wrap { overflow-x: auto; margin-top: var(--aw-space-md); }
.requirements-table { width: 100%; border-collapse: collapse; text-align: left; font-size: var(--aw-font-size-sm); }
.requirements-table caption { text-align: left; color: var(--aw-color-text-secondary); font-size: 12px; padding-bottom: var(--aw-space-sm); }
.requirements-table th { color: var(--aw-color-text-secondary); background: var(--aw-color-panel-secondary); font-weight: 500; white-space: nowrap; }
.requirements-table th, .requirements-table td { padding: 12px; border-bottom: 1px solid var(--aw-color-border); vertical-align: middle; }
.source-cell { min-width: 115px; }
.source-cell strong { font-weight: 500; }
.source-cell small { display: block; margin-top: 4px; color: var(--aw-color-text-secondary); }
.title-cell { min-width: 220px; line-height: 1.7; }
.context-label { margin-left: 8px; color: var(--aw-color-text-secondary); font-size: 11px; }
.page-link { color: var(--aw-color-primary); text-decoration: none; white-space: nowrap; }
.page-link:hover { text-decoration: underline; }
.detail-toggle { color: var(--aw-color-primary); border: 1px solid var(--aw-color-border); border-radius: var(--aw-radius-sm); background: transparent; padding: 5px 10px; cursor: pointer; white-space: nowrap; }
.detail-toggle:focus-visible, .page-link:focus-visible { outline: 2px solid var(--aw-color-primary); outline-offset: 3px; }
.detail-row td { padding: 0; }
.requirement-detail { padding: 20px; border-left: 3px solid var(--aw-color-primary); background: var(--aw-color-background); line-height: 1.8; }
.requirement-detail h2 { margin: 0 0 12px; font-size: var(--aw-font-size-md); font-weight: 500; }
.requirement-detail blockquote { margin: 0 0 16px; padding: 12px 16px; background: var(--aw-color-panel-secondary); color: var(--aw-color-text-primary); white-space: pre-wrap; overflow-wrap: anywhere; border-left: 2px solid var(--aw-color-border); }
.detail-label { color: var(--aw-color-text-secondary); margin: 8px 0; font-size: 12px; }
.critical-note { color: var(--aw-color-warning); font-size: 12px; }
@media (max-width: 1500px) { .filters { grid-template-columns: minmax(260px, 2fr) repeat(2, minmax(145px, 1fr)); } }
@media (max-width: 900px) { .filters { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); } .filters > :first-child { grid-column: 1 / -1; } }
.empty-next { display: flex; gap: var(--aw-space-md); align-items: center; justify-content: center; flex-wrap: wrap; padding-bottom: var(--aw-space-md); }
</style>
