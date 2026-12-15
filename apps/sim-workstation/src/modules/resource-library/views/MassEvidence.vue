<script setup lang="ts">
import type { MassReceipts } from '../nativeMass'
defineProps<{ evidence: MassReceipts }>()
</script>

<template>
  <details v-if="evidence?.initialize?.preparationFrames" data-testid="mass-evidence">
    <summary>质量回读 · {{ evidence.initialize.blueprintId }} · {{ evidence.initialize.readbackMassKg }} kg
      {{ evidence.stop?.driftDetected ? '· 检出漂移' : '' }}</summary>
    <p>原值 {{ evidence.initialize.beforeMassKg }} kg · 目标 {{ evidence.initialize.targetMassKg }} kg · 资源 {{ evidence.initialize.resourceId }} v{{ evidence.initialize.resourceVersion }}</p>
    <p v-for="row in evidence" :key="row?.state">
      {{ row?.state === 'restored' ? '停止恢复' : row?.state === 'rolled-back' ? '失败回滚' : '初始化' }}
      <span v-for="frame in row?.preparationFrames" :key="frame.frame"> · 帧 {{ frame.frame }} {{ frame.readbackMassKg }} kg</span>
    </p>
    <p v-if="!evidence.stop && evidence.initialize.state === 'applied'">尚无停止恢复回执</p>
  </details>
</template>
