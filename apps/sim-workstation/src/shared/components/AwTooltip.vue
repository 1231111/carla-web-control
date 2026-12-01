<template>
  <el-tooltip
    :content="content"
    :placement="placement"
    :disabled="disabled"
    :effect="effect"
    class="aw-tooltip"
    data-testid="aw-tooltip"
  >
    <span class="aw-tooltip-trigger" :aria-label="content">
      <slot />
    </span>
  </el-tooltip>
</template>

<script setup lang="ts">
import { ElTooltip } from 'element-plus'

withDefaults(
  defineProps<{
    /** 提示内容；空字符串时不显示。 */
    content?: string
    placement?: 'top' | 'top-start' | 'top-end' | 'bottom' | 'bottom-start' | 'bottom-end' | 'left' | 'right'
    disabled?: boolean
    effect?: 'dark' | 'light'
  }>(),
  { content: '', placement: 'top', disabled: false, effect: 'dark' },
)
</script>

<style scoped>
.aw-tooltip-trigger {
  display: inline-flex;
  align-items: center;
}
</style>
