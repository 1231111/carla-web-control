<!-- src/modules/dashboard/views/DashboardView.vue — P02 管理首页占位页。
  只搭结构：欢迎说明 + 8 个模块快捷入口（标题/说明/未接入标识）+ 工作站入口；
  不放任何业务数字（无项目数/任务数/运行数等假数据）。 -->
<script setup lang="ts">
import { AwButton, AwPanel, AwStatusTag } from '../../../shared/components'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import { ADMIN_NAV_ITEMS } from '../../../app/layout/nav'

function openWorkstation(): void {
  window.open('/sim-workstation', '_blank', 'noopener')
}
</script>

<template>
  <AdminPageContainer title="管理首页" subtitle="自动驾驶 AI 在环测试平台 · 管理平台框架（P02）">
    <div class="dashboard" data-testid="dashboard-view">
      <AwPanel title="欢迎使用测试管理平台">
        <p class="welcome">
          本页为管理首页占位。管理平台的 8 个模块尚未接入真实业务（见下方入口），
          仿真工作站保持独立全屏窗口，不挂管理布局。
        </p>
        <AwButton variant="primary" data-testid="dashboard-open-workstation" @click="openWorkstation">
          进入仿真工作站
        </AwButton>
      </AwPanel>
      <div class="module-grid">
        <AwPanel
          v-for="item in ADMIN_NAV_ITEMS"
          :key="item.name"
          :title="item.title"
          class="module-card"
        >
          <p class="module-desc">{{ item.description }}</p>
          <div class="module-foot">
            <AwStatusTag status="warning" label="未接入" />
            <RouterLink :to="item.path" class="module-link">进入 →</RouterLink>
          </div>
        </AwPanel>
      </div>
    </div>
  </AdminPageContainer>
</template>

<style scoped>
.dashboard {
  display: flex;
  flex-direction: column;
  gap: var(--aw-space-lg);
}
.welcome {
  margin: 0 0 var(--aw-space-md);
  color: var(--aw-color-text-primary);
  font-size: var(--aw-font-size-md);
  line-height: var(--aw-line-height);
}
.module-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: var(--aw-space-lg);
}
.module-card {
  min-width: 0;
}
.module-desc {
  margin: 0 0 var(--aw-space-md);
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-md);
  line-height: var(--aw-line-height);
}
.module-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.module-link {
  color: var(--aw-color-primary);
  text-decoration: none;
  font-size: var(--aw-font-size-md);
}
.module-link:hover {
  text-decoration: underline;
}
</style>
