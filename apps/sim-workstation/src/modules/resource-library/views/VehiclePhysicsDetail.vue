<script setup lang="ts">
import { computed, ref } from 'vue'
import type { ManagedResource } from '../contracts/index'
import { AwSelect, AwTable } from '../../../shared/components'
import { physicsSummary, physicsVersions } from '../models/vehiclePhysics'

const props = defineProps<{ resource: ManagedResource }>()
const selectedVersion = ref<string | number | null>(props.resource.version)
const versions = computed(() => physicsVersions(props.resource))
const options = computed(() => versions.value.map(({ version }) => ({
  label: (version === props.resource.version ? '当前版本 v' : '历史版本 v') + version, value: version,
})))
const selected = computed(() => versions.value.find(row => row.version === selectedVersion.value) ?? versions.value[0])
const summary = computed(() => physicsSummary(selected.value?.config.physicsProfile))
const columns = [
  { prop: 'label', label: '车轮参数', width: 198 },
  { prop: 'FL', label: '左前' }, { prop: 'FR', label: '右前' },
  { prop: 'RL', label: '左后' }, { prop: 'RR', label: '右后' },
]
</script>

<template>
  <section v-if="selected" class="physics" aria-label="车辆物理参数" data-testid="vehicle-physics">
    <header>
      <strong>车辆物理参数</strong>
      <AwSelect v-if="options.length > 1" v-model="selectedVersion" class="versions" size="small"
        aria-label="物理参数版本" :options="options" :clearable="false" />
      <span v-else>v{{ selected.version }}</span>
      <span v-if="selected.version !== resource.version" class="notice">历史版本仅供核对，编辑与导出使用当前版本</span>
    </header>
    <template v-if="summary">
      <p>
        {{ summary.native ? 'CARLA 原生参数记录' : '参考文件登记，来源待核验' }} · {{ summary.blueprint }}
      </p>
      <p class="notice">仅保存参数记录，未应用到车辆，未完成实车标定。</p>
      <dl>
        <div v-for="[label, value] in summary.dimensions" :key="label">
          <dt>{{ label }}</dt><dd>{{ value }}</dd>
        </div>
      </dl>
      <p v-if="summary.native" class="hint">重心设置可能是相对偏移量，不能据此确定重心离地高度。轮胎摩擦倍率与路面附着系数分别核验。</p>
      <details open>
        <summary>参数来源与摘要</summary>
        <dl>
          <div v-for="[label, value] in summary.provenance" :key="label">
            <dt>{{ label }}</dt><dd>{{ value }}</dd>
          </div>
        </dl>
        <p v-if="!summary.native" class="hash">参考文件 SHA-256　<code>{{ summary.documentSha256 }}</code></p>
        <p class="hash">参数 SHA-256　<code>{{ summary.sha256 }}</code></p>
      </details>
      <details open>
        <summary>四轮参数</summary>
        <AwTable :columns="columns" :data="summary.wheelRows" aria-label="四轮参数" row-key="label" size="small" />
      </details>
    </template>
    <p v-else class="notice">{{ selected.config.physicsProfile == null ? '本版本未登记物理参数' : '无法识别物理参数格式或来源，请核对原始配置' }}</p>
    <details :key="selected.version">
      <summary>查看 v{{ selected.version }} 配置 JSON</summary>
      <pre>{{ JSON.stringify(selected.config, null, 2) }}</pre>
    </details>
  </section>
  <slot v-else />
</template>

<style scoped>
.physics {
  border-block: 1px solid var(--aw-color-border);
  padding-block: var(--aw-space-md);
  font-size: var(--aw-font-size-md);
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
header {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--aw-space-md);
}
.versions { width: 148px; }
.notice { color: var(--aw-color-warning); }
.hint, dt, .hash { color: var(--aw-color-text-secondary); }
.hash { font-size: var(--aw-font-size-sm); }
.physics p { margin-block: var(--aw-space-sm); }
dl {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr));
  gap: var(--aw-space-sm) var(--aw-space-md);
}
dd { margin: var(--aw-space-xs) 0 0; }
summary { cursor: pointer; color: var(--aw-color-info); padding-block: var(--aw-space-xs); }
pre {
  background: var(--aw-color-panel-secondary);
  padding: var(--aw-space-sm);
  border-radius: var(--aw-radius-sm);
  overflow: auto;
  max-height: 40vh;
  font-size: var(--aw-font-size-sm);
}
</style>
