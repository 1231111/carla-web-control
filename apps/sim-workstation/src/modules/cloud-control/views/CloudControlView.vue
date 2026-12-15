<script setup lang="ts">
import { computed, inject } from 'vue'
import { routeLocationKey } from 'vue-router'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import FleetControl from './FleetControl.vue'

const route = inject(routeLocationKey, null)
const selected = computed(() => typeof route?.query.runId === 'string' ? route.query.runId : undefined)
</script>

<template>
  <AdminPageContainer title="云控协同" subtitle="自建云控服务 · 基本安全消息（BSM）校验与车辆协同调度">
    <div class="cloud-control" data-testid="cloud-control-view">
      <FleetControl :run-id="selected" />
      <p class="muted">旧版合成报文服务已停用，外部云控BSM注入入口已关闭。各VUT协同调度指令捕获以当前 Run 的逐帧记录为准。
        可从 <RouterLink to="/sim-workstation">CARLA 仿真工作站</RouterLink> 查看单车，或在
        <RouterLink to="/data-center">数据中心</RouterLink>查找历史运行记录。
        旧记录无法证明四车协同测试已通过。
      </p>
    </div>
  </AdminPageContainer>
</template>

<style scoped>
.cloud-control { display: flex; flex-direction: column; gap: var(--aw-space-lg); }
.muted { color: var(--aw-color-text-secondary); line-height: 1.7; }
.muted a { color: var(--aw-color-info); }
</style>
