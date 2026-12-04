/**
 * src/shared/components/toast.ts — P01 设计系统：Toast 统一服务。
 * 页面不得各自实现 Toast，一律调用本服务（总规格 §4、任务单交互规则）。
 * 底层为 Element Plus ElMessage，样式由平台 token（html.dark 下的 --el-*）统一。
 */
import { ElMessage } from 'element-plus'
import type { ToastOptions } from './types'

function show(options: ToastOptions) {
  return ElMessage({
    message: options.message,
    type: options.type ?? 'info',
    duration: options.duration ?? 3000,
    plain: true,
  })
}

export const toast = {
  success: (message: string, duration?: number) =>
    show({ message, type: 'success', duration }),
  info: (message: string, duration?: number) =>
    show({ message, type: 'info', duration }),
  warning: (message: string, duration?: number) =>
    show({ message, type: 'warning', duration }),
  error: (message: string, duration?: number) =>
    show({ message, type: 'error', duration }),
  /** 通用入口；type 非法时 ElMessage 内部会处理，此处只做类型收窄。 */
  show,
}

export default toast
