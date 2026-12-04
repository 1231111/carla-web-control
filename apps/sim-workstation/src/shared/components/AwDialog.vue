<template>
  <el-dialog
    v-model="visible"
    :title="title"
    :width="width"
    :close-on-click-modal="false"
    :close-on-press-escape="closeOnEsc"
    :aria-label="ariaLabel || title || undefined"
    class="aw-dialog"
    data-testid="aw-dialog"
    @close="emit('close')"
    @open="emit('open')"
  >
    <slot />
    <template #footer>
      <div class="aw-dialog-footer">
        <AwButton v-if="showCancel" variant="default" :disabled="confirmLoading" @click="onCancel">
          {{ cancelText }}
        </AwButton>
        <AwButton variant="primary" :loading="confirmLoading" @click="onConfirm">
          {{ confirmText }}
        </AwButton>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ElDialog } from 'element-plus'
import AwButton from './AwButton.vue'

const props = withDefaults(
  defineProps<{
    /** v-model：是否显示。 */
    modelValue?: boolean
    title?: string
    width?: string | number
    /** 是否显示“取消”按钮（默认 true）。 */
    showCancel?: boolean
    confirmText?: string
    cancelText?: string
    /** 确认按钮加载态（异步确认时保持弹窗打开）。 */
    confirmLoading?: boolean
    /** 是否允许 Esc 关闭（默认 true）。点击遮罩不关闭，须点按钮或 X。 */
    closeOnEsc?: boolean
    /** 无障碍标签；不传时使用 title。 */
    ariaLabel?: string
  }>(),
  { modelValue: false, title: '', width: '480px', showCancel: true, confirmText: '确定', cancelText: '取消', confirmLoading: false, closeOnEsc: true },
)

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  /** 点“确认”；弹窗不自动关闭，由调用方在确认完成后自行关闭（支持异步确认）。 */
  (e: 'confirm'): void
  /** 点“取消”；弹窗自动关闭。 */
  (e: 'cancel'): void
  (e: 'close'): void
  (e: 'open'): void
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

function onConfirm() {
  emit('confirm')
}
function onCancel() {
  emit('cancel')
  visible.value = false
}
</script>

<style scoped>
.aw-dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: var(--aw-space-sm);
}
</style>
