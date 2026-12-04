<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import LiveCarlaControls from '../components/LiveCarlaControls.vue'
import { useLiveEngineStore } from '../stores/liveEngine'
const live = useLiveEngineStore()
onMounted(() => live.acquire())
onBeforeUnmount(() => live.release())
</script>

<template>
  <AdminPageContainer title="车辆运行" subtitle="CARLA工作站内可完成相同操作；所有执行以真实回执为准。">
    <div data-testid="live-control-view"><LiveCarlaControls /></div>
  </AdminPageContainer>
</template>
