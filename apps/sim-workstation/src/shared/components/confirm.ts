/**
 * src/shared/components/confirm.ts — P01 设计系统：Confirm 统一服务。
 * 页面不得各自实现确认弹窗，一律调用本服务（总规格 §4、任务单交互规则）。
 * 底层为 Element Plus ElMessageBox.confirm；返回 Promise<boolean>，
 * 用户点“确认” resolve(true)，点“取消”或关闭（Esc/遮罩/X）resolve(false)，
 * 调用方用 await 判断即可，不用再 catch。
 */
import { ElMessageBox } from 'element-plus'
import type { ConfirmOptions } from './types'

export async function confirmDialog(options: ConfirmOptions): Promise<boolean> {
  try {
    await ElMessageBox.confirm(options.message, options.title ?? '确认', {
      confirmButtonText: options.confirmText ?? '确定',
      cancelButtonText: options.cancelText ?? '取消',
      type: options.type ?? 'warning',
      closeOnClickModal: false,
    })
    return true
  } catch {
    return false
  }
}

export default confirmDialog
