/**
 * src/shared/components/index.ts — P01 设计系统：公共组件统一导出。
 * 页面一律从本文件导入组件与服务，不得直接 import Element Plus 原生组件
 * （保证样式与行为只由设计系统定义，避免各页面自造一套）。
 */
export { default as AwButton } from './AwButton.vue'
export type { ButtonVariant } from './AwButton.vue'
export { default as AwInput } from './AwInput.vue'
export type { InputType } from './AwInput.vue'
export { default as AwSelect } from './AwSelect.vue'
export { default as AwSlider } from './AwSlider.vue'
export { default as AwDialog } from './AwDialog.vue'
export { default as AwDrawer } from './AwDrawer.vue'
export type { DrawerDirection } from './AwDrawer.vue'
export { default as AwTabs } from './AwTabs.vue'
export type { TabsType } from './AwTabs.vue'
export { default as AwTable } from './AwTable.vue'
export { default as AwTooltip } from './AwTooltip.vue'
export { default as AwDropdown } from './AwDropdown.vue'
export { default as AwContextMenu } from './AwContextMenu.vue'
export { default as AwStatusTag } from './AwStatusTag.vue'
export { default as AwPanel } from './AwPanel.vue'
export { default as AwSplitPanel } from './AwSplitPanel.vue'
export { default as AwTree } from './AwTree.vue'
export { default as AwEmpty } from './AwEmpty.vue'
export { default as AwLoading } from './AwLoading.vue'
export { default as AwError } from './AwError.vue'

/** Toast / Confirm 统一服务（不要每个页面各写一套）。 */
export { toast } from './toast'
export { confirmDialog } from './confirm'

/** 共享类型。 */
export type {
  ComponentSize,
  StatusKind,
  OptionItem,
  TabItem,
  TableColumnItem,
  TreeNodeItem,
  MenuItem,
  ToastOptions,
  ConfirmOptions,
} from './types'

/** 设计系统版本（与总规格 §4 对应；组件清单变更时同步更新）。 */
export const AW_DESIGN_SYSTEM_VERSION = '1.0.0'

/** 全部 20 个公共项（18 个组件 + Toast/Confirm 2 个服务），供文档与测试枚举。 */
export const AW_DESIGN_SYSTEM_ITEMS = [
  'AwButton',
  'AwInput',
  'AwSelect',
  'AwSlider',
  'AwDialog',
  'AwDrawer',
  'AwTabs',
  'AwTable',
  'AwTooltip',
  'AwDropdown',
  'AwContextMenu',
  'toast',
  'confirmDialog',
  'AwStatusTag',
  'AwPanel',
  'AwSplitPanel',
  'AwTree',
  'AwEmpty',
  'AwLoading',
  'AwError',
] as const
