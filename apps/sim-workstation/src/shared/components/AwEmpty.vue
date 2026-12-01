<template>
  <el-empty :description="description" class="aw-empty" data-testid="aw-empty">
    <template v-if="$slots.actions" #extra><slot name="actions" /></template>
  </el-empty>
</template>

<script setup lang="ts">
import { ElEmpty } from 'element-plus'

withDefaults(
  defineProps<{
    /** 空状态描述文字。 */
    description?: string
  }>(),
  { description: '暂无数据' },
)
</script>

<style scoped>
.aw-empty {
  --el-empty-fill-color: var(--aw-color-panel-secondary);
  color: var(--aw-color-text-secondary);
}
</style>
