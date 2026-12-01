import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import type { Component } from 'vue'
import { nextTick } from 'vue'
import ElementPlus from 'element-plus'
import * as lib from './index'
import AwButton from './AwButton.vue'
import AwInput from './AwInput.vue'
import AwSelect from './AwSelect.vue'
import AwSlider from './AwSlider.vue'
import AwDialog from './AwDialog.vue'
import AwDrawer from './AwDrawer.vue'
import AwTabs from './AwTabs.vue'
import AwTable from './AwTable.vue'
import AwTooltip from './AwTooltip.vue'
import AwDropdown from './AwDropdown.vue'
import AwContextMenu from './AwContextMenu.vue'
import AwStatusTag from './AwStatusTag.vue'
import AwPanel from './AwPanel.vue'
import AwSplitPanel from './AwSplitPanel.vue'
import AwTree from './AwTree.vue'
import AwEmpty from './AwEmpty.vue'
import AwLoading from './AwLoading.vue'
import AwError from './AwError.vue'

/** 带 Element Plus 插件挂载（el-* 组件需要全局注册/指令）。 */
function mountWithPlugins(
  component: Component,
  options: Parameters<typeof mount>[1] = {},
) {
  return mount(component, { global: { plugins: [ElementPlus] }, ...options })
}

afterEach(() => {
  // 清掉 teleport 到 body 的弹窗/抽屉/消息等，避免相互干扰。
  document.body.innerHTML = ''
})

describe('统一导出（index.ts）', () => {
  it('20 个公共项全部可导入', () => {
    expect(lib.AW_DESIGN_SYSTEM_ITEMS).toHaveLength(20)
    for (const name of lib.AW_DESIGN_SYSTEM_ITEMS) {
      expect((lib as unknown as Record<string, unknown>)[name]).toBeDefined()
    }
    expect(typeof lib.toast.success).toBe('function')
    expect(typeof lib.toast.error).toBe('function')
    expect(typeof lib.confirmDialog).toBe('function')
    expect(lib.AW_DESIGN_SYSTEM_VERSION).toBe('1.0.0')
  })
})

describe('AwButton', () => {
  it('渲染文字与 primary 变体', () => {
    const wrapper = mountWithPlugins(AwButton, {
      props: { variant: 'primary' },
      slots: { default: '保存' },
    })
    expect(wrapper.text()).toContain('保存')
    expect(wrapper.classes()).toContain('el-button--primary')
  })

  it('点击触发 click；禁用/加载时不触发', async () => {
    const wrapper = mountWithPlugins(AwButton, { slots: { default: '点我' } })
    await wrapper.trigger('click')
    expect(wrapper.emitted('click')).toHaveLength(1)

    const disabled = mountWithPlugins(AwButton, {
      props: { disabled: true },
      slots: { default: '禁用的' },
    })
    await disabled.trigger('click')
    expect(disabled.emitted('click')).toBeUndefined()

    const loading = mountWithPlugins(AwButton, {
      props: { loading: true },
      slots: { default: '加载中' },
    })
    expect(loading.classes()).toContain('is-loading')
    await loading.trigger('click')
    expect(loading.emitted('click')).toBeUndefined()
  })

  it('非法 variant 告警并回落到 default', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const wrapper = mountWithPlugins(AwButton, {
      // 故意传非法值验证回落（mount 的 props 类型不做字面量校验，故不加 @ts-expect-error）
      props: { variant: 'rainbow' },
      slots: { default: '非法' },
    })
    expect(wrapper.classes()).not.toContain('el-button--primary')
    expect(warn).toHaveBeenCalledWith(expect.stringContaining('[AwButton]'))
    warn.mockRestore()
  })
})

describe('AwInput', () => {
  it('渲染初始值，输入触发 update:modelValue', async () => {
    const wrapper = mountWithPlugins(AwInput, { props: { modelValue: 'abc', placeholder: '请输入' } })
    const input = wrapper.find('input')
    expect((input.element as HTMLInputElement).value).toBe('abc')
    await input.setValue('xyz')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['xyz'])
  })

  it('type=password 渲染密码框', () => {
    const wrapper = mountWithPlugins(AwInput, { props: { type: 'password' } })
    expect(wrapper.find('input').attributes('type')).toBe('password')
  })
})

describe('AwSelect', () => {
  it('渲染占位与选项', () => {
    const wrapper = mountWithPlugins(AwSelect, {
      props: {
        modelValue: null,
        placeholder: '请选择车辆',
        options: [
          { label: '轿车', value: 'sedan' },
          { label: '卡车', value: 'truck', disabled: true },
        ],
      },
    })
    expect(wrapper.text()).toContain('请选择车辆')
    expect(wrapper.props('options')).toHaveLength(2)
  })
})

describe('AwSlider', () => {
  it('挂载渲染', () => {
    const wrapper = mountWithPlugins(AwSlider, { props: { modelValue: 30, min: 0, max: 100 } })
    expect(wrapper.find('.el-slider').exists()).toBe(true)
  })

  it('max <= min 时告警', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    mountWithPlugins(AwSlider, { props: { modelValue: 5, min: 10, max: 5 } })
    expect(warn).toHaveBeenCalledWith(expect.stringContaining('[AwSlider]'))
    warn.mockRestore()
  })
})

describe('AwDialog', () => {
  it('显示时标题在 body 中；点确认触发 confirm 且不自动关闭', async () => {
    const wrapper = mountWithPlugins(AwDialog, {
      props: { modelValue: true, title: '示例弹窗' },
      slots: { default: '内容' },
      attachTo: document.body,
    })
    await nextTick()
    await nextTick()
    expect(document.body.querySelector('.el-dialog')?.textContent).toContain('示例弹窗')
    const buttons = [...document.body.querySelectorAll('.el-dialog__footer .el-button')]
    expect(buttons).toHaveLength(2)
    ;(buttons[1] as HTMLElement).click()
    await nextTick()
    expect(wrapper.emitted('confirm')).toHaveLength(1)
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it('点取消触发 cancel 并关闭', async () => {
    const wrapper = mountWithPlugins(AwDialog, {
      props: { modelValue: true, title: '示例弹窗' },
      attachTo: document.body,
    })
    await nextTick()
    await nextTick()
    const buttons = [...document.body.querySelectorAll('.el-dialog__footer .el-button')]
    ;(buttons[0] as HTMLElement).click()
    await nextTick()
    expect(wrapper.emitted('cancel')).toHaveLength(1)
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([false])
    wrapper.unmount()
  })
})

describe('AwDrawer', () => {
  it('显示时标题在 body 中', async () => {
    const wrapper = mountWithPlugins(AwDrawer, {
      props: { modelValue: true, title: '属性抽屉' },
      attachTo: document.body,
    })
    await nextTick()
    await nextTick()
    expect(document.body.querySelector('.el-drawer')?.textContent).toContain('属性抽屉')
    wrapper.unmount()
  })
})

describe('AwTabs', () => {
  const tabs = [
    { name: 'a', label: '页签A' },
    { name: 'b', label: '页签B' },
  ]
  it('渲染页签，点击切换触发 change', async () => {
    const wrapper = mountWithPlugins(AwTabs, { props: { modelValue: 'a', tabs } })
    expect(wrapper.text()).toContain('页签A')
    expect(wrapper.text()).toContain('页签B')
    await wrapper.find('#tab-b').trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['b'])
    expect(wrapper.emitted('change')?.[0]).toEqual(['b'])
  })

  it('非法激活名告警并回落到第一个可用页签', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const wrapper = mountWithPlugins(AwTabs, { props: { modelValue: 'nope', tabs } })
    expect(wrapper.text()).toContain('页签A')
    expect(warn).toHaveBeenCalledWith(expect.stringContaining('[AwTabs]'))
    warn.mockRestore()
  })
})

describe('AwTable', () => {
  const columns = [
    { prop: 'name', label: '名称' },
    { prop: 'speed', label: '速度', sortable: true },
  ]
  const data = [
    { id: 1, name: '车辆A', speed: 12 },
    { id: 2, name: '车辆B', speed: 8 },
  ]
  it('渲染列与行数据，空数据时显示空文本', async () => {
    const wrapper = mountWithPlugins(AwTable, { props: { columns, data } })
    // el-table 的单元格在第二轮 nextTick 后才填入，需等两轮。
    await nextTick()
    await nextTick()
    expect(wrapper.text()).toContain('车辆A')
    expect(wrapper.text()).toContain('车辆B')
    const empty = mountWithPlugins(AwTable, { props: { columns, data: [] } })
    await nextTick()
    await nextTick()
    expect(empty.text()).toContain('暂无数据')
  })

  it('点击行触发 row-click', async () => {
    const wrapper = mountWithPlugins(AwTable, { props: { columns, data } })
    await nextTick()
    await wrapper.find('.el-table__row').trigger('click')
    expect(wrapper.emitted('row-click')?.[0]?.[0]).toMatchObject({ name: '车辆A' })
  })
})

describe('AwTooltip', () => {
  it('渲染触发元素', () => {
    const wrapper = mountWithPlugins(AwTooltip, {
      props: { content: '提示内容' },
      slots: { default: '悬停我' },
    })
    expect(wrapper.text()).toContain('悬停我')
  })
})

describe('AwDropdown', () => {
  it('渲染触发按钮与菜单项', async () => {
    const wrapper = mountWithPlugins(AwDropdown, {
      props: {
        label: '操作',
        items: [
          { label: '编辑', key: 'edit' },
          { label: '删除', key: 'delete', danger: true },
        ],
      },
    })
    expect(wrapper.text()).toContain('操作')
    await wrapper.find('.aw-dropdown-trigger').trigger('click')
    await nextTick()
    expect(document.body.textContent).toContain('编辑')
    expect(document.body.textContent).toContain('删除')
  })
})

describe('AwContextMenu', () => {
  const items = [
    { label: '定位', key: 'locate' },
    { label: '删除', key: 'delete', danger: true },
    { label: '禁用项', key: 'disabled', disabled: true },
  ]
  it('显示菜单项，点击触发 select 并关闭', async () => {
    const wrapper = mountWithPlugins(AwContextMenu, {
      props: { modelValue: true, x: 100, y: 80, items },
    })
    expect(wrapper.text()).toContain('定位')
    expect(wrapper.text()).toContain('删除')
    const menuItems = wrapper.findAll('[role="menuitem"]')
    await menuItems[0].trigger('click')
    expect(wrapper.emitted('select')?.[0]).toEqual(['locate'])
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([false])
  })

  it('Esc 关闭菜单', async () => {
    const wrapper = mountWithPlugins(AwContextMenu, {
      props: { modelValue: true, x: 10, y: 10, items },
    })
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await nextTick()
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([false])
  })
})

describe('AwStatusTag', () => {
  it('各状态渲染对应样式与文字', () => {
    // 根节点是 el-tag 的 transition 桩，样式类在内层 .el-tag 上。
    const ok = mountWithPlugins(AwStatusTag, { props: { status: 'success', label: '运行中' } })
    expect(ok.text()).toContain('运行中')
    expect(ok.find('.el-tag').classes()).toContain('el-tag--success')
    const danger = mountWithPlugins(AwStatusTag, { props: { status: 'danger', label: '异常' } })
    expect(danger.find('.el-tag').classes()).toContain('el-tag--danger')
  })

  it('可关闭时点 X 触发 close', async () => {
    const wrapper = mountWithPlugins(AwStatusTag, {
      props: { status: 'info', label: '信息', closable: true },
    })
    const closeBtn = wrapper.find('.el-tag__close')
    expect(closeBtn.exists()).toBe(true)
    await closeBtn.trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })

  it('非法 status 告警并回落到 default', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const wrapper = mountWithPlugins(AwStatusTag, {
      // 故意传非法值验证回落（mount 的 props 类型不做字面量校验，故不加 @ts-expect-error）
      props: { status: 'rainbow', label: '非法' },
    })
    expect(wrapper.text()).toContain('非法')
    expect(warn).toHaveBeenCalledWith(expect.stringContaining('[AwStatusTag]'))
    warn.mockRestore()
  })
})

describe('AwPanel', () => {
  it('渲染标题与内容；点折叠触发 update:collapsed', async () => {
    const wrapper = mountWithPlugins(AwPanel, {
      props: { title: '场景属性', subtitle: '副标题', collapsible: true, collapsed: false },
      slots: { default: '面板内容' },
    })
    expect(wrapper.text()).toContain('场景属性')
    expect(wrapper.text()).toContain('面板内容')
    await wrapper.find('.aw-panel-collapse').trigger('click')
    expect(wrapper.emitted('update:collapsed')?.[0]).toEqual([true])
  })

  it('collapsed 时内容区隐藏', () => {
    const wrapper = mountWithPlugins(AwPanel, {
      props: { title: '面板', collapsed: true },
      slots: { default: '面板内容' },
    })
    expect(wrapper.find('.aw-panel-body').attributes('style')).toContain('display: none')
  })
})

describe('AwSplitPanel', () => {
  it('渲染左右插槽；方向键调整宽度', async () => {
    const wrapper = mountWithPlugins(AwSplitPanel, {
      props: { modelValue: 50 },
      slots: { left: '<div>左内容</div>', right: '<div>右内容</div>' },
    })
    expect(wrapper.text()).toContain('左内容')
    expect(wrapper.text()).toContain('右内容')
    await wrapper.find('[data-testid="aw-split-divider"]').trigger('keydown', { key: 'ArrowRight' })
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([52])
    await wrapper.find('[data-testid="aw-split-divider"]').trigger('keydown', { key: 'ArrowLeft' })
    expect(wrapper.emitted('update:modelValue')?.[1]).toEqual([50])
  })

  it('折叠左侧后显示展开条，点击恢复', async () => {
    const wrapper = mountWithPlugins(AwSplitPanel, {
      props: { modelValue: 40, leftTitle: '左侧' },
      slots: { left: '<div>左内容</div>', right: '<div>右内容</div>' },
    })
    await wrapper.find('[aria-label="折叠左侧面板"]').trigger('click')
    expect(wrapper.emitted('collapse')?.[0]).toEqual(['left', true])
    expect(wrapper.text()).not.toContain('左内容')
    await wrapper.find('[aria-label="展开左侧面板"]').trigger('click')
    expect(wrapper.text()).toContain('左内容')
  })
})

describe('AwTree', () => {
  const data = [
    { id: 1, label: '节点1', children: [{ id: 2, label: '节点2' }] },
    { id: 3, label: '节点3' },
  ]
  it('渲染节点，点击触发 node-click', async () => {
    const wrapper = mountWithPlugins(AwTree, { props: { data, defaultExpandAll: true } })
    await nextTick()
    expect(wrapper.text()).toContain('节点1')
    expect(wrapper.text()).toContain('节点2')
    await wrapper.find('.el-tree-node__content').trigger('click')
    expect(wrapper.emitted('node-click')?.[0]?.[0]).toMatchObject({ id: 1, label: '节点1' })
  })
})

describe('AwEmpty', () => {
  it('渲染空状态描述', () => {
    const wrapper = mountWithPlugins(AwEmpty, { props: { description: '没有场景' } })
    expect(wrapper.text()).toContain('没有场景')
  })
})

describe('AwLoading', () => {
  it('loading 时显示遮罩与文字，否则不显示', () => {
    const on = mountWithPlugins(AwLoading, {
      props: { loading: true, text: '加载场景中' },
      slots: { default: '<div>内容</div>' },
    })
    expect(on.text()).toContain('加载场景中')
    expect(on.find('.aw-loading-overlay').exists()).toBe(true)
    const off = mountWithPlugins(AwLoading, {
      props: { loading: false },
      slots: { default: '<div>内容</div>' },
    })
    expect(off.find('.aw-loading-overlay').exists()).toBe(false)
    expect(off.text()).toContain('内容')
  })
})

describe('AwError', () => {
  it('渲染标题与详情，点重试触发 retry', async () => {
    const wrapper = mountWithPlugins(AwError, {
      props: { title: '出错了', message: '网络错误' },
    })
    expect(wrapper.text()).toContain('出错了')
    expect(wrapper.text()).toContain('网络错误')
    await wrapper.find('[data-testid="aw-error"] button').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
  })
})
