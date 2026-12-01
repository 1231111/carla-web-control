<template>
  <el-tree
    :data="data"
    :props="{ children: 'children', label: 'label', disabled: 'disabled' }"
    :node-key="nodeKey"
    :default-expand-all="defaultExpandAll"
    :show-checkbox="checkable"
    :default-checked-keys="checkedKeys"
    :empty-text="emptyText"
    :aria-label="ariaLabel || undefined"
    class="aw-tree"
    data-testid="aw-tree"
    @node-click="onNodeClick"
    @check-change="onCheckChange"
  />
</template>

<script setup lang="ts">
import { ElTree } from 'element-plus'
import type { TreeNodeItem } from './types'

withDefaults(
  defineProps<{
    /** 树数据；节点字段为 id / label / children / disabled。 */
    data?: TreeNodeItem[]
    /** 节点唯一键字段（默认 id）。 */
    nodeKey?: string
    /** 是否默认展开全部。 */
    defaultExpandAll?: boolean
    /** 是否可勾选。 */
    checkable?: boolean
    /** 默认勾选的节点 key 列表。 */
    checkedKeys?: Array<string | number>
    emptyText?: string
    /** 无障碍标签。 */
    ariaLabel?: string
  }>(),
  { data: () => [], nodeKey: 'id', defaultExpandAll: false, checkable: false, checkedKeys: () => [], emptyText: '暂无数据' },
)

const emit = defineEmits<{
  /** 点击节点；payload 为节点数据。 */
  (e: 'node-click', node: TreeNodeItem): void
  /** 勾选变化；payload 为节点数据与勾选状态。 */
  (e: 'check-change', node: TreeNodeItem, checked: boolean): void
}>()

function onNodeClick(data: TreeNodeItem) {
  emit('node-click', data)
}
function onCheckChange(data: TreeNodeItem, checked: boolean) {
  emit('check-change', data, checked)
}
</script>

<style scoped>
.aw-tree {
  --el-tree-node-hover-bg-color: var(--aw-color-panel-secondary);
  --el-tree-text-color: var(--aw-color-text-primary);
  background: transparent;
  color: var(--aw-color-text-primary);
  font-size: var(--aw-font-size-md);
}
</style>
