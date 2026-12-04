<!-- src/app/layout/ModulePlaceholder.vue — P02 管理平台框架：模块占位页。
  8 个管理模块在 P02 只搭结构：标题、说明、未接入状态，不放任何业务数据；
  真实性层级“未接入功能”，明确写待哪个阶段实现。 -->
<script setup lang="ts">
import { AwEmpty, AwPanel, AwStatusTag } from '../../shared/components'
import AdminPageContainer from './AdminPageContainer.vue'

defineProps<{
  title: string
  description: string
  stageNote: string
}>()
</script>

<template>
  <AdminPageContainer :title="title" subtitle="管理平台框架（P02）——本模块为占位页">
    <AwPanel :title="title" data-testid="module-placeholder">
      <div class="placeholder-body">
        <AwStatusTag status="warning" label="未接入" data-testid="module-not-connected" />
        <p class="placeholder-desc">{{ description }}</p>
        <AwEmpty description="模块未接入，暂无业务数据" />
        <p class="placeholder-stage">{{ stageNote }}</p>
      </div>
    </AwPanel>
  </AdminPageContainer>
</template>

<style scoped>
.placeholder-body {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--aw-space-md);
}
.placeholder-desc {
  margin: 0;
  color: var(--aw-color-text-primary);
  font-size: var(--aw-font-size-md);
  line-height: var(--aw-line-height);
}
.placeholder-stage {
  margin: 0;
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-md);
}
</style>
