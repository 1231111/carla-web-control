<script setup lang="ts">
/** 兼容入口：旧质量回执与新全参数证据统一由 DynamicsEvidence 渲染。
 * 旧调用把 MassReceipts 放在 evidence 里，这里自动识别转 legacy。 */
import { computed } from 'vue'
import type { MassReceipts } from '../nativeMass'
import DynamicsEvidence from './DynamicsEvidence.vue'
const props = defineProps<{ evidence?: unknown; legacy?: MassReceipts | null }>()
const isLegacy = computed(() => !!props.evidence && typeof props.evidence === 'object'
  && 'initialize' in (props.evidence as Record<string, unknown>))
</script>

<template>
  <DynamicsEvidence data-testid="mass-evidence"
    :evidence="isLegacy ? undefined : evidence"
    :legacy="legacy ?? (isLegacy ? evidence as MassReceipts : null)" />
</template>
