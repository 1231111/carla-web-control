<script setup lang="ts">
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import DataCenterView from './DataCenterView.vue'
</script>

<template>
  <AdminPageContainer title="数据中心" subtitle="运行数据编目、来源关联、导出与归档；缺失数据与清理影响均明确列出。">
    <DataCenterView />
  </AdminPageContainer>
</template>
