<template>
  <el-table
    v-loading="loading"
    :data="data"
    :stripe="stripe"
    :border="border"
    :size="elSize"
    :row-key="rowKey ?? undefined"
    :empty-text="emptyText"
    :aria-label="ariaLabel || undefined"
    class="aw-table"
    data-testid="aw-table"
    @row-click="onRowClick"
    @sort-change="onSortChange"
  >
    <el-table-column
      v-for="col in columns"
      :key="col.prop"
      :prop="col.prop"
      :label="col.label"
      :width="col.width"
      :sortable="col.sortable ? 'custom' : false"
    />
  </el-table>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ElTable, ElTableColumn } from 'element-plus'
import type { ComponentSize, TableColumnItem } from './types'

const props = withDefaults(
  defineProps<{
    /** 列定义；空数组时只渲染空表体。 */
    columns?: TableColumnItem[]
    /** 行数据（每行至少含列 prop 对应的字段）。 */
    data?: Array<Record<string, unknown>>
    emptyText?: string
    stripe?: boolean
    border?: boolean
    size?: ComponentSize
    /** 加载态：显示遮罩。 */
    loading?: boolean
    /** 行键字段；不传时用行索引。 */
    rowKey?: string
    /** 无障碍标签。 */
    ariaLabel?: string
  }>(),
  { columns: () => [], data: () => [], emptyText: '暂无数据', stripe: false, border: true, size: 'medium', loading: false },
)

const emit = defineEmits<{
  (e: 'row-click', row: Record<string, unknown>): void
  (e: 'sort-change', payload: { prop: string | null; order: string | null }): void
}>()

const elSize = computed(() =>
  props.size === 'small' ? 'small' : props.size === 'large' ? 'large' : 'default',
)

function onRowClick(row: Record<string, unknown>) {
  emit('row-click', row)
}
function onSortChange(payload: { prop: string | null; order: string | null }) {
  emit('sort-change', payload)
}
</script>

<style scoped>
.aw-table { width: 100%; --el-table-border-color: var(--aw-color-border);
  --el-table-header-bg-color: var(--aw-color-panel-secondary);
  --el-table-row-hover-bg-color: var(--aw-color-panel-secondary);
  font-size: 12.5px; font-variant-numeric: tabular-nums; --el-table-cell-padding: 5px 0; }
.aw-table :deep(.el-table__empty-block) { min-height: 44px; }
.aw-table :deep(.el-table__empty-text) { line-height: 44px; font-size: 12px; }
</style>
