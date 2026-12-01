import { afterEach, describe, expect, it } from 'vitest'
import { nextTick } from 'vue'
import { toast } from './toast'
import { confirmDialog } from './confirm'

afterEach(() => {
  document.body.innerHTML = ''
})

describe('toast 服务', () => {
  it('success 显示消息并可关闭', async () => {
    const handler = toast.success('保存成功')
    await nextTick()
    await nextTick()
    const el = document.body.querySelector('.el-message')
    expect(el).not.toBeNull()
    expect(el?.textContent).toContain('保存成功')
    handler.close()
    await nextTick()
  })

  it('error 显示错误消息', async () => {
    const handler = toast.error('出错了')
    await nextTick()
    await nextTick()
    expect(document.body.querySelector('.el-message--error')).not.toBeNull()
    handler.close()
    await nextTick()
  })
})

describe('confirm 服务', () => {
  it('点确认返回 true', async () => {
    const result = confirmDialog({ title: '确认', message: '确定删除吗？' })
    await nextTick()
    await nextTick()
    const box = document.body.querySelector('.el-message-box')
    expect(box).not.toBeNull()
    const buttons = [...(box?.querySelectorAll('.el-message-box__btns .el-button') ?? [])]
    expect(buttons).toHaveLength(2)
    // 确认按钮是 primary（第二个）。
    ;(buttons[1] as HTMLElement).click()
    await expect(result).resolves.toBe(true)
  })

  it('点取消返回 false', async () => {
    const result = confirmDialog({ title: '确认', message: '确定删除吗？' })
    await nextTick()
    await nextTick()
    const box = document.body.querySelector('.el-message-box')
    const buttons = [...(box?.querySelectorAll('.el-message-box__btns .el-button') ?? [])]
    expect(buttons).toHaveLength(2)
    ;(buttons[0] as HTMLElement).click()
    await expect(result).resolves.toBe(false)
  })
})
