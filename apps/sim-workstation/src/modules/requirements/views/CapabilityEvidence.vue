<script setup lang="ts">
import { computed } from 'vue'
import { capabilityLabels, parseRegistry, type CapabilityRegistry } from '../models/capabilityRegistry'
import { TENDER_REQUIREMENTS } from '../models/catalog'
import { pageDestination } from '../../../app/layout/nav'

const props = defineProps<{ registry: CapabilityRegistry; frozen?: boolean }>()
const checked = computed(() => {
  try { return parseRegistry(props.registry) } catch { return null }
})
const titles = new Map(TENDER_REQUIREMENTS.map(item => [item.sourceBlock, item.title]))
const levels: Record<string, string> = {
  'native-observation': '引擎观测', configuration: '配置校验', software: '软件验证',
  unverified: '待验证', documentation: '文档核对',
}
</script>

<template>
  <section class="capabilities" data-testid="capability-evidence">
    <template v-if="checked">
      <p>{{ frozen ? 'Run 冻结版本' : '服务当前版本' }} {{ checked.version }} · {{ checked.capabilities.length }} 项映射 · {{ checked.productionAccepted ? '已通过生产验收' : '尚未通过生产验收' }}</p>
      <p class="digest">SHA-256 {{ checked.sha256 }}</p>
      <p>能力状态描述产品范围。单次执行结果以该 Run 的回执和指标为准。</p>
      <details v-for="entry in checked.capabilities" :key="entry.id">
        <summary>
          <strong>{{ entry.clause }} · {{ titles.get(entry.clause) }}</strong>
          <span>{{ capabilityLabels[entry.status] }} · {{ levels[entry.evidenceLevel] ?? entry.evidenceLevel }}</span>
        </summary>
        <dl>
          <dt>引擎应用</dt><dd>{{ entry.engineApplication }}</dd>
          <dt>回读范围</dt><dd>{{ entry.readback }}</dd>
          <dt>限制</dt><dd>{{ entry.limitations.join('。') }}</dd>
          <dt>产品路径</dt><dd>
            <RouterLink :to="pageDestination(entry.productPath)" :title="entry.productPath">进入对应功能页 →</RouterLink> · {{ entry.version }}
            <template v-if="!frozen">
              · <RouterLink to="/reports">查看测评报告 →</RouterLink>
              · <RouterLink to="/data-center">查看证据档案 →</RouterLink>
            </template>
          </dd>
        </dl>
      </details>
    </template>
    <p v-else role="alert">缺少完整的能力映射，无法核对版本。</p>
  </section>
</template>

<style scoped>
.capabilities { font-size: 13px; line-height: 1.65; overflow-wrap: anywhere; }
.capabilities summary { cursor: pointer; padding: 7px 0; border-top: 1px solid #64748b44; }
.capabilities summary span { display: inline-block; margin-left: 16px; color: var(--aw-text-secondary, #94a3b8); }
.capabilities dl { display: grid; grid-template-columns: 76px minmax(0, 1fr); gap: 5px; }
.capabilities dd { margin: 0; }
.digest { font-family: monospace; }
.capabilities a { color: var(--aw-primary, #38bdf8); }
</style>
