<template>
  <el-dropdown
    :trigger="trigger"
    :disabled="disabled"
    :size="elSize"
    class="aw-dropdown"
    data-testid="aw-dropdown"
    @command="onCommand"
  >
    <span class="aw-dropdown-trigger" aria-haspopup="menu">
      <slot>
        <AwButton variant="default" :size="size" :disabled="disabled">{{ label }}</AwButton>
      </slot>
    </span>
    <template #dropdown>
      <el-dropdown-menu role="menu">
        <el-dropdown-item
          v-for="item in items"
          :key="item.key"
          :command="item.key"
          :disabled="item.disabled"
          :class="{ 'is-danger': item.danger }"
        >
          {{ item.label }}
        </el-dropdown-item>
      </el-dropdown-menu>
    </template>
  </el-dropdown>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ElDropdown, ElDropdownMenu, ElDropdownItem } from 'element-plus'
import AwButton from './AwButton.vue'
import type { ComponentSize, MenuItem } from './types'

const props = withDefaults(
  defineProps<{
    /** 菜单项；空数组时下拉为空。 */
    items?: MenuItem[]
    /** 触发方式。 */
    trigger?: 'click' | 'hover'
    disabled?: boolean
    size?: ComponentSize
    /** 无默认插槽时触发按钮的文字。 */
    label?: string
  }>(),
  { items: () => [], trigger: 'click', disabled: false, size: 'medium', label: '更多操作' },
)

const emit = defineEmits<{
  /** 选择菜单项，payload 为所选项的 key。 */
  (e: 'command', key: string): void
}>()

const elSize = computed(() =>
  props.size === 'small' ? 'small' : props.size === 'large' ? 'large' : 'default',
)

function onCommand(key: string | number) {
  emit('command', String(key))
}
</script>

<style scoped>
.aw-dropdown-trigger {
  display: inline-flex;
  align-items: center;
  cursor: pointer;
}
.aw-dropdown-trigger .is-danger {
  color: var(--aw-color-danger);
}
</style>
