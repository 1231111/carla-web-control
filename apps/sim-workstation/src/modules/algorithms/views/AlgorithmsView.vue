<!-- src/modules/algorithms/views/AlgorithmsView.vue — P16 管理业务：算法真实页。
  注册、版本、类型、协议、输入输出契约、健康检查。健康文案诚实：
  只用“未验证 / 未接入 / 契约已验证，未接入 / 校验失败”，绝不显示“已连接/正常”。 -->
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import { useRecordSelection } from '../../../app/layout/useRecordSelection'
import {
  AwButton, AwDialog, AwInput, AwPanel, AwSelect, AwStatusTag, AwTable, toast,
} from '../../../shared/components'
import {
  useAlgorithmsStore, algorithmHealthLabel, algorithmProtocolLabel, algorithmTypeLabel,
  validateContractShape,
} from '../stores/algorithms'
import { api } from '../api/index'
import { type AlgorithmProtocol, type AlgorithmType } from '../contracts/index'
import type { TableColumnItem } from '../../../shared/components'

const props = defineProps<{ embedded?: boolean }>()
const store = useAlgorithmsStore()
const { notice, selectRow, loaded } = useRecordSelection({
  path: props.embedded ? '/resource-library' : '/algorithms', label: '算法模型', records: () => store.items, select: store.select,
  reload: refresh,
})

const columns: TableColumnItem[] = [
  { prop: 'name', label: '名称' },
  { prop: 'typeLabel', label: '类型', width: 90 },
  { prop: 'protocolLabel', label: '协议', width: 130 },
  { prop: 'versionLabel', label: '版本', width: 80 },
  { prop: 'healthLabel', label: '契约状态', width: 190 },
]
const rows = computed(() =>
  store.items.map((a) => ({
    id: a.id,
    name: a.name,
    typeLabel: algorithmTypeLabel(a.type),
    protocolLabel: algorithmProtocolLabel(a.protocol),
    versionLabel: `v${a.version}`,
    healthLabel: algorithmHealthLabel(a.health),
  })),
)

const dialogOpen = ref(false)
const editingId = ref<string | null>(null)
const editingVersion = ref<number | null>(null)
const formName = ref('')
const formType = ref<AlgorithmType>('perception')
const formProtocol = ref<AlgorithmProtocol>('http')
const formContract = ref('')
const formParams = ref('')
const formEnvironment = ref('')
const saving = ref(false)

const CONTRACT_PLACEHOLDER = '{\n  "input": { "image": { "type": "object" } },\n  "output": { "detections": { "type": "array" } }\n}'

function parseJsonField(text: string, label: string, required: boolean): Record<string, unknown> | null {
  const trimmed = text.trim()
  if (!trimmed) {
    if (required) toast.error(`${label}：不能为空`)
    return required ? null : {}
  }
  try {
    const parsed = JSON.parse(trimmed) as unknown
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      toast.error(`${label}：必须是 JSON 对象`)
      return null
    }
    return parsed as Record<string, unknown>
  } catch {
    toast.error(`${label}：JSON 解析失败`)
    return null
  }
}

function openCreate(): void {
  editingId.value = null
  editingVersion.value = null
  formName.value = ''
  formType.value = 'perception'
  formProtocol.value = 'http'
  formContract.value = CONTRACT_PLACEHOLDER
  formParams.value = ''
  formEnvironment.value = ''
  dialogOpen.value = true
}
async function openEdit(): Promise<void> {
  let a = store.selected
  if (!a) return
  const plugin = a.params?.brakePlugin as Record<string, unknown> | undefined
  if (plugin?.transport === 'wasm' && !plugin.moduleBase64) {
    const selectedId = a.id
    try { a = await api.getAlgorithm(selectedId) }
    catch (e) { toast.error(e instanceof Error ? e.message : String(e)); return }
    if (store.selected?.id !== selectedId) return
  }
  editingId.value = a.id
  editingVersion.value = a.version
  formName.value = a.name
  formType.value = a.type
  formProtocol.value = a.protocol
  formContract.value = JSON.stringify(a.contract, null, 2)
  formParams.value = JSON.stringify(a.params ?? {}, null, 2)
  formEnvironment.value = JSON.stringify(a.environment ?? {}, null, 2)
  dialogOpen.value = true
}
async function save(): Promise<void> {
  const contract = parseJsonField(formContract.value, '契约', true)
  if (!contract) return
  const shapeError = validateContractShape(contract)
  if (shapeError) {
    toast.error(shapeError)
    return
  }
  const params = parseJsonField(formParams.value, '参数', false)
  if (!params) return
  const environment = parseJsonField(formEnvironment.value, '环境', false)
  if (!environment) return
  saving.value = true
  try {
    if (editingId.value) {
      await store.update(editingId.value, {
        expectedVersion: editingVersion.value ?? undefined,
        name: formName.value,
        type: formType.value,
        protocol: formProtocol.value,
        contract: contract as Record<string, Record<string, unknown>>,
        params,
        environment,
      })
      toast.success('算法已更新（类型/协议/契约变化时自动升版并重置健康为未验证）')
    } else {
      await store.create({
        name: formName.value,
        type: formType.value,
        protocol: formProtocol.value,
        contract: contract as Record<string, Record<string, unknown>>,
        params,
        environment,
      })
      toast.success('算法已注册')
    }
    dialogOpen.value = false
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    saving.value = false
  }
}
async function onHealthCheck(): Promise<void> {
  const a = store.selected
  if (!a) return
  try {
    const updated = await store.healthCheck(a.id)
    toast.success(`健康检查完成：${algorithmHealthLabel(updated.health)}`)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
async function refresh(): Promise<void> {
  try {
    await store.load()
    loaded()
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
function healthTagStatus(health: string): 'default' | 'primary' | 'success' | 'warning' | 'danger' | 'info' {
  if (health === 'contract_valid') return 'success'
  if (health === 'failed') return 'danger'
  if (health === 'not_connected') return 'info'
  return 'warning'
}

onMounted(() => {
  refresh()
})
</script>

<template>
  <component :is="embedded ? 'div' : AdminPageContainer" title="算法模型" subtitle="管理算法版本与协议，选中模型后可查看输入输出契约并执行健康检查">
    <AwPanel title="算法列表" subtitle="契约验证只检查字段结构，实际接入状态需另行确认" data-testid="algorithms-panel">
      <template #header-actions>
        <AwButton data-testid="algorithms-refresh" :loading="store.loading" @click="refresh">刷新</AwButton>
        <AwButton variant="primary" data-testid="algorithms-new" @click="openCreate">注册算法</AwButton>
      </template>
      <p v-if="store.error" class="p16-error" role="alert" data-testid="algorithms-error">{{ store.error }}</p>
      <p v-else-if="notice" class="p16-hint" role="status">{{ notice }}</p>
      <AwTable
        :columns="columns"
        :data="rows"
        :loading="store.loading"
        row-key="id"
        :border="false"
        max-height="45vh"
        highlight-current-row
        :current-row-key="store.selectedId ?? undefined"
        aria-label="选择算法查看契约"
        :empty-text="store.error ? '算法加载失败' : '暂无算法'"
        @row-click="selectRow"
      />
    </AwPanel>

    <AwPanel v-if="store.selected" class="algorithm-detail" :title="store.selected.name" data-testid="algorithms-detail">
      <template #header-actions>
        <AwButton data-testid="algorithms-edit" @click="openEdit">编辑</AwButton>
        <AwButton
          variant="primary"
          data-testid="algorithms-health-check"
          :loading="store.checkingId === store.selected.id"
          @click="onHealthCheck"
        >
          健康检查
        </AwButton>
      </template>
      <div class="algorithm-summary">
        <AwStatusTag :status="healthTagStatus(store.selected.health)" :label="algorithmHealthLabel(store.selected.health)" />
        <span>{{ algorithmTypeLabel(store.selected.type) }} · {{ algorithmProtocolLabel(store.selected.protocol) }} · v{{ store.selected.version }}</span>
        <span v-if="store.selected.history.length" class="p16-hint">
          历史版本 {{ store.selected.history.map((h) => `v${String(h.version ?? '?')}`).join('、') }}
        </span>
      </div>
      <div class="contract-grid">
        <div>
          <h4>输入输出契约</h4>
          <pre class="p16-json">{{ JSON.stringify(store.selected.contract, null, 2) }}</pre>
        </div>
        <div v-if="store.selected.healthDetail">
          <h4>最近一次检查 <span class="p16-hint">{{ store.selected.healthDetail.checkedAt }}</span></h4>
          <p v-for="c in store.selected.healthDetail.checks" :key="c.name">
            <AwStatusTag :status="c.passed ? 'success' : 'danger'" :label="c.passed ? '通过' : '失败'" />
            {{ c.name }} · {{ c.detail }}
          </p>
        </div>
      </div>
    </AwPanel>

    <AwDialog
      v-model="dialogOpen"
      :title="editingId ? '编辑算法' : '注册算法'"
      width="min(620px, 94vw)"
      :confirm-loading="saving"
      @confirm="save"
    >
      <div class="p16-form">
        <label>名称</label>
        <AwInput v-model="formName" placeholder="算法名称" />
        <label>类型</label>
        <AwSelect
          v-model="formType"
          :options="[
            { label: '感知', value: 'perception' },
            { label: '规划', value: 'planning' },
            { label: '控制', value: 'control' },
            { label: '端到端', value: 'end_to_end' },
            { label: '其他', value: 'other' },
          ]"
        />
        <label>协议</label>
        <AwSelect
          v-model="formProtocol"
          :options="[
            { label: 'HTTP', value: 'http' },
            { label: 'gRPC', value: 'grpc' },
            { label: 'ROS 2', value: 'ros2' },
            { label: 'MCP', value: 'mcp' },
            { label: '无协议（未接入）', value: 'none' },
          ]"
        />
        <label>输入输出契约（JSON，input 和 output 均须为非空对象）</label>
        <AwInput v-model="formContract" type="textarea" :rows="5" :placeholder="CONTRACT_PLACEHOLDER" />
        <label>参数（JSON，可选）</label>
        <AwInput v-model="formParams" type="textarea" placeholder="{}" />
        <label>环境（JSON，可选）</label>
        <AwInput v-model="formEnvironment" type="textarea" placeholder="{}" />
      </div>
    </AwDialog>
  </component>
</template>

<style scoped>
.algorithm-detail { overflow-wrap: anywhere; }
.aw-table :deep(.el-table__row) { cursor: pointer; }
.algorithm-summary {
  display: flex;
  flex-wrap: wrap;
  gap: var(--aw-space-md);
  align-items: center;
}
.contract-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(340px, 100%), 1fr));
  gap: var(--aw-space-lg);
}
.contract-grid h4 { margin: var(--aw-space-lg) 0 var(--aw-space-sm); }
.contract-grid h4 span { margin-left: var(--aw-space-sm); font-weight: normal; }
.p16-form {
  display: flex;
  flex-direction: column;
  gap: var(--aw-space-sm);
}
.p16-form label {
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-md);
}
.p16-error {
  color: var(--aw-color-danger);
}
.p16-hint {
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-sm);
}
.p16-json {
  max-height: 300px;
  margin: 0;
  background: var(--aw-color-panel-secondary);
  padding: var(--aw-space-sm);
  border-radius: var(--aw-radius-sm);
  overflow: auto;
  font-size: var(--aw-font-size-sm);
}
</style>
