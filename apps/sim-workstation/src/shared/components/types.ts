/**
 * src/shared/components/types.ts — P01 设计系统：公共组件的共享类型。
 * 全部类型均为设计系统内复用，页面不得各自重定义同名结构。
 */

/** 组件尺寸（统一命名：small / medium / large）。 */
export type ComponentSize = 'small' | 'medium' | 'large'

/** 状态种类（统一命名；default 为中性）。 */
export type StatusKind = 'default' | 'primary' | 'success' | 'warning' | 'danger' | 'info'

/** 下拉框 / 菜单的选项。 */
export interface OptionItem {
  label: string
  value: string | number
  disabled?: boolean
}

/** Tabs 的页签。 */
export interface TabItem {
  name: string
  label: string
  disabled?: boolean
}

/** Table 的列定义。 */
export interface TableColumnItem {
  prop: string
  label: string
  width?: string | number
  sortable?: boolean
}

/** Tree 的节点（Element Plus ElTree 直接识别 label/children/disabled）。 */
export interface TreeNodeItem {
  id: string | number
  label: string
  children?: TreeNodeItem[]
  disabled?: boolean
}

/** 下拉菜单 / 右键菜单的菜单项。 */
export interface MenuItem {
  label: string
  key: string
  disabled?: boolean
  /** 危险操作（红色显示），如“删除”。 */
  danger?: boolean
}

/** Toast 选项。 */
export interface ToastOptions {
  message: string
  type?: 'success' | 'info' | 'warning' | 'error'
  /** 毫秒；0 表示不自动关闭。 */
  duration?: number
}

/** Confirm 选项。 */
export interface ConfirmOptions {
  title?: string
  message: string
  confirmText?: string
  cancelText?: string
  type?: 'warning' | 'info' | 'error'
}
