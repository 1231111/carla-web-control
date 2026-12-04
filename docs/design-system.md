# 设计系统（P01）

> 总规格 §4。版本 1.0.0（2026-12-01）。代码位置：`apps/sim-workstation/src/shared/`。
> 本阶段只建系统、不迁移现有页面：工作站现有页面（`src/views/Workstation.vue`、`src/components/ControlPanel.vue`）仍用自有样式，迁移到新组件是 P03 的工作。
> 模块划分按 `AGENTS.md` §4（用户决定）：`src/shared/` 为设计系统；`src/modules/simulation/`（虚拟仿真）与 `src/modules/workstation/`（工作站外壳）在 P03/P04 落地。

## 1. 主题 token

### 1.1 颜色基线（总规格 §4，11 色）

| Token（CSS 变量） | TS 导出（`themeColors`） | 色值 | 用途 |
|---|---|---|---|
| `--aw-color-background` | `background` | #0B1120 | 工作站背景 |
| `--aw-color-panel` | `panel` | #111827 | 面板 |
| `--aw-color-panel-secondary` | `panelSecondary` | #1E293B | 次级面板 |
| `--aw-color-border` | `border` | #334155 | 边框 |
| `--aw-color-text-primary` | `textPrimary` | #F8FAFC | 主文字 |
| `--aw-color-text-secondary` | `textSecondary` | #94A3B8 | 次文字 |
| `--aw-color-primary` | `primary` | #3B82F6 | 主操作 |
| `--aw-color-success` | `success` | #22C55E | 成功 |
| `--aw-color-warning` | `warning` | #F59E0B | 警告 |
| `--aw-color-danger` | `danger` | #EF4444 | 异常 |
| `--aw-color-info` | `info` | #38BDF8 | 信息 |

运行时以 `src/shared/theme/tokens.css` 为准；`src/shared/theme/tokens.ts` 是其类型化镜像（`themeColors` / `themeSpacing` / `themeRadius` / `themeFontSize` / `themeCssVars`），两者必须保持一致，测试会校验。

### 1.2 语义 token（P01 扩展）

| 类别 | 变量 | 值 |
|---|---|---|
| 间距 | `--aw-space-xs/sm/md/lg/xl` | 4 / 8 / 12 / 16 / 24 px |
| 圆角 | `--aw-radius-sm/md/lg/xl` | 4 / 6 / 8 / 10 px |
| 字号 | `--aw-font-size-xs/sm/md/lg/xl` | 11 / 12 / 13 / 14 / 16 px |
| 字重 | `--aw-font-weight-normal/medium/bold` | 400 / 600 / 700 |
| 行高 | `--aw-line-height` | 1.5 |

### 1.3 Element Plus 深色主题

`main.ts` 引入 `element-plus/theme-chalk/dark/css-vars.css`，给 `<html>` 加 `dark` 类，
再由 `tokens.css` 在 `html.dark` 下覆盖 `--el-color-primary/success/warning/danger/info`
（含 light-3/5/7/8/9 与 dark-2 混合色）及背景/文字/边框/填充变量，
使 Element Plus 组件与平台深色一致，不出现默认浅色。
`main.ts` 含明确校验：Element Plus 未加载时抛出错误，不静默失败。

## 2. 组件目录（共 20 项：18 个组件 + Toast/Confirm 2 个服务）

底层说明：Element Plus 有对应件的用 Element Plus 包一层并统一样式；
没有对应件的自研（AwContextMenu、AwPanel、AwSplitPanel、AwLoading、AwError）。
统一命名：尺寸 `small / medium / large`；状态 `default / primary / success / warning / danger / info`；
非法 prop 值一律控制台告警并回落到安全默认值（`validate.ts` 的 `fallbackIfInvalid`）。

### AwButton（按钮，Element Plus ElButton 包裹）
| 项 | 内容 |
|---|---|
| Props | `variant`（primary/success/warning/danger/info/default，默认 default）、`size`（small/medium/large，默认 medium）、`loading`（默认 false）、`disabled`（默认 false）、`plain`（默认 false）、`text`（默认 false）、`ariaLabel` |
| Events | `click`（loading/disabled 时不触发） |
| Slots | default（按钮文字） |
| 状态 | 默认 / hover / 激活 / 加载 / 禁用 / 朴素 / 文字 |
| 可访问性 | `aria-label`（不传时用按钮文字） |

### AwInput（输入框，ElInput 包裹）
| 项 | 内容 |
|---|---|
| Props | `modelValue`（string\|number）、`placeholder`、`disabled`、`clearable`（默认 true）、`type`（text/password/number/textarea，默认 text）、`size`、`maxlength`、`ariaLabel` |
| Events | `update:modelValue`、`change`、`focus`、`blur`、`clear`、`enter` |
| Slots | `prefix`、`suffix` |
| 状态 | 默认 / 聚焦 / 禁用 / 可清空 / 密码可见切换（type=password 时） |
| 可访问性 | `aria-label`（不传时用 placeholder） |

### AwSelect（下拉框，ElSelect 包裹）
| 项 | 内容 |
|---|---|
| Props | `modelValue`（string\|number\|null）、`options`（`OptionItem[]`，默认 []）、`placeholder`（默认“请选择”）、`disabled`、`clearable`（默认 true）、`size`、`ariaLabel` |
| Events | `update:modelValue`、`change`、`focus`、`blur`、`clear` |
| 状态 | 默认 / 打开 / 禁用 / 空选项（显示“无数据”） |
| 可访问性 | `aria-label`（不传时用 placeholder） |

### AwSlider（滑块，ElSlider 包裹）
| 项 | 内容 |
|---|---|
| Props | `modelValue`（number，默认 0）、`min`（默认 0）、`max`（默认 100，必须大于 min，否则告警并按 min+1 处理）、`step`（默认 1）、`disabled`、`showInput`（默认 false）、`ariaLabel` |
| Events | `update:modelValue`、`change` |
| 状态 | 默认 / 拖动 / 禁用 / 带输入框 |

### AwDialog（弹窗，ElDialog 包裹）
| 项 | 内容 |
|---|---|
| Props | `modelValue`（v-model，是否显示）、`title`、`width`（默认 480px）、`showCancel`（默认 true）、`confirmText`（默认“确定”）、`cancelText`（默认“取消”）、`confirmLoading`（默认 false）、`closeOnEsc`（默认 true）、`ariaLabel` |
| Events | `update:modelValue`、`confirm`、`cancel`、`close`、`open` |
| Slots | default（内容） |
| 关闭规则 | 点击遮罩不关闭；Esc 按 `closeOnEsc`；点“取消”自动关闭；点“确认”只触发 `confirm`，不自动关闭（调用方在确认完成后自行关闭，支持异步确认；`confirmLoading` 时确认按钮加载） |
| 可访问性 | `aria-label`（不传时用 title） |

### AwDrawer（抽屉，ElDrawer 包裹）
| 项 | 内容 |
|---|---|
| Props | `modelValue`（v-model）、`title`、`direction`（rtl/ltr/ttb/btt，默认 rtl）、`size`（默认 30%）、`showClose`（默认 true）、`ariaLabel` |
| Events | `update:modelValue`、`close`、`open` |
| Slots | default、`footer` |
| 关闭规则 | 点击遮罩不关闭；Esc 关闭；点 X 关闭 |

### AwTabs（Tabs，ElTabs 包裹）
| 项 | 内容 |
|---|---|
| Props | `modelValue`（v-model，激活页签 name）、`tabs`（`TabItem[]`）、`type`（''/card/border-card，默认 ''） |
| Events | `update:modelValue`、`change` |
| Slots | 以页签 `name` 命名的具名插槽（每页签内容） |
| 状态 | 激活名不在 tabs 内时告警并回落到第一个可用页签；禁用页签不可点 |

### AwTable（Table，ElTable 包裹）
| 项 | 内容 |
|---|---|
| Props | `columns`（`TableColumnItem[]`）、`data`（`Record<string, unknown>[]`）、`emptyText`（默认“暂无数据”）、`stripe`（默认 false）、`border`（默认 true）、`size`、`loading`（默认 false，显示遮罩）、`rowKey`、`ariaLabel` |
| Events | `row-click`、`sort-change`（列 `sortable` 时为 custom 排序） |
| 状态 | 默认 / 条纹 / 排序 / 加载 / 空数据 |

### AwTooltip（Tooltip，ElTooltip 包裹）
| 项 | 内容 |
|---|---|
| Props | `content`、`placement`（默认 top）、`disabled`、`effect`（dark/light，默认 dark） |
| Slots | default（触发元素） |

### AwDropdown（Dropdown，ElDropdown 包裹）
| 项 | 内容 |
|---|---|
| Props | `items`（`MenuItem[]`）、`trigger`（click/hover，默认 click）、`disabled`、`size`、`label`（无默认插槽时触发按钮文字，默认“更多操作”） |
| Events | `command`（payload 为所选项的 key） |
| Slots | default（触发元素；不传时渲染 AwButton） |
| 可访问性 | 触发器 `aria-haspopup="menu"`；危险项用 `danger` 标红 |

### AwContextMenu（右键菜单，自研；Element Plus 无对应件）
| 项 | 内容 |
|---|---|
| Props | `modelValue`（v-model，是否显示）、`x`、`y`（视口坐标）、`items`（`MenuItem[]`） |
| Events | `update:modelValue`、`select`（payload 为所选项的 key） |
| 状态 | 超出视口时自动向内收；空 items 显示“无可用操作”；禁用项不可点 |
| 关闭规则 | 点菜单外任意处关闭；Esc 关闭；选中有项后关闭 |
| 可访问性 | `role="menu"` / `role="menuitem"` / `aria-disabled` |

### Toast（服务，ElMessage 包裹）
| 项 | 内容 |
|---|---|
| API | `toast.success(message, duration?)` / `toast.info` / `toast.warning` / `toast.error` / `toast.show({ message, type, duration })` |
| 规则 | 页面不得各自实现 Toast，一律调用本服务；`duration` 默认 3000 ms，0 表示不自动关闭 |

### Confirm（服务，ElMessageBox 包裹）
| 项 | 内容 |
|---|---|
| API | `confirmDialog({ title?, message, confirmText?, cancelText?, type? }): Promise<boolean>` |
| 规则 | 页面不得各自实现确认弹窗，一律调用本服务；点“确认” resolve(true)，点“取消”或关闭 resolve(false)，调用方 `await` 判断即可，不用再 catch；点击遮罩不关闭 |

### AwStatusTag（状态标签，ElTag 包裹）
| 项 | 内容 |
|---|---|
| Props | `status`（default/primary/success/warning/danger/info，默认 default）、`label`、`size`（默认 small）、`closable`（默认 false） |
| Events | `close`（closable 且点 X 时） |
| Slots | default（优先于 label） |
| 状态 | label 为空且无插槽时控制台告警并渲染为空 |

### AwPanel（面板，自研；Element Plus 无对应件）
| 项 | 内容 |
|---|---|
| Props | `title`、`subtitle`、`collapsible`（默认 false）、`collapsed`（v-model，是否已折叠）、`bordered`（默认 true）、`ariaLabel` |
| Events | `update:collapsed` |
| Slots | default、`header-actions` |
| 状态 | 折叠时只显示头部；`role="region"`，折叠按钮含 `aria-expanded` |

### AwSplitPanel（分栏面板，自研；Element Plus 无对应件）
| 项 | 内容 |
|---|---|
| Props | `modelValue`（v-model，左侧宽度百分比，默认 50）、`min`（默认 25）、`max`（默认 75）、`leftCollapsible` / `rightCollapsible`（默认 true）、`leftTitle` / `rightTitle` |
| Events | `update:modelValue`、`collapse`（side, collapsed） |
| Slots | `left`、`right` |
| 交互 | 分隔条拖动调宽（钳制在 min–max，非法值告警并钳制）；分隔条键盘 ←/→ 每次 2%；两侧可折叠（折叠后显示展开条，展开恢复折叠前宽度）；分隔条 `role="separator"`，`aria-valuenow` 为当前左宽 |

### AwTree（Tree，ElTree 包裹）
| 项 | 内容 |
|---|---|
| Props | `data`（`TreeNodeItem[]`，节点字段 id/label/children/disabled）、`nodeKey`（默认 id）、`defaultExpandAll`（默认 false）、`checkable`（默认 false）、`checkedKeys`、`emptyText`（默认“暂无数据”）、`ariaLabel` |
| Events | `node-click`（payload 节点数据）、`check-change`（payload 节点数据与勾选状态） |

### AwEmpty（空状态，ElEmpty 包裹）
| 项 | 内容 |
|---|---|
| Props | `description`（默认“暂无数据”） |
| Slots | `actions`（操作区，如按钮） |

### AwLoading（加载态，自研遮罩）
| 项 | 内容 |
|---|---|
| Props | `loading`（默认 false）、`text`（默认“加载中…”） |
| Slots | default（被遮罩的内容） |
| 状态 | `loading` 为 true 时显示半透明遮罩 + 转圈 + 文字；`role="status"`，`aria-live="polite"`，`aria-busy` |

### AwError（错误态，自研）
| 项 | 内容 |
|---|---|
| Props | `title`（默认“加载失败”）、`message`、`showRetry`（默认 true）、`retryText`（默认“重试”） |
| Events | `retry` |
| 可访问性 | `role="alert"` |

## 3. 用法示例

```vue
<script setup lang="ts">
import { ref } from 'vue'
import { AwButton, AwDialog, AwPanel, AwSplitPanel, toast, confirmDialog } from '@/shared/components'
// 注：本仓库未配 @ 别名，实际导入用相对路径 '../shared/components'。
// 别名配置属于 P02/P03 的工程事项，P01 不动 vite.config.ts。

const show = ref(false)
const leftWidth = ref(55)
async function onDelete() {
  if (await confirmDialog({ title: '删除确认', message: '确定删除该场景吗？', type: 'warning' })) {
    toast.success('已删除')
  }
}
</script>

<template>
  <AwSplitPanel v-model="leftWidth" left-title="对象树" right-title="属性">
    <template #left>…</template>
    <template #right>
      <AwPanel title="场景属性" collapsible>
        <AwButton variant="primary" @click="show = true">打开弹窗</AwButton>
        <AwButton variant="danger" @click="onDelete">删除</AwButton>
      </AwPanel>
    </template>
  </AwSplitPanel>
  <AwDialog v-model="show" title="示例弹窗" @confirm="show = false">内容…</AwDialog>
</template>
```

## 4. 扩展规则（新组件如何加）

1. 在 `src/shared/components/` 新建 `AwXxx.vue`（自研）或包裹 Element Plus 对应件；类型放 `types.ts`，非法值用 `validate.ts` 的 `fallbackIfInvalid` 处理。
2. Props 一律类型化 + `withDefaults` 默认值；Emits 用对象语法声明；禁用/加载态命名统一（`disabled` / `loading`）；加 `data-testid="aw-xxx"` 与必要的 `aria-*` 属性。
3. 样式只用平台 token（`var(--aw-*)`）与 Element Plus 变量，不得写死色值；不在组件里写全局选择器。
4. 在 `index.ts` 导出组件与类型，并在 `AW_DESIGN_SYSTEM_ITEMS` 里登记。
5. 在 `src/shared/components/components.test.ts`（或对应测试文件）补至少一个挂载渲染测试；交互组件补 props/事件测试。
6. 在本文档第 2 节补组件条目（参数/事件/状态表）。
7. 不得直接 import Element Plus 原生组件到页面；不得在页面里复制设计系统已有组件的行为。
8. 新依赖须为总规格 §3 基线内（Vue 3 / TS / Vite / Pinia / Element Plus / Three.js / ECharts / Axios / Vitest / Playwright），超出须批准。

## 5. 不在 P01 范围内

- 现有工作站页面不迁移到新组件（P03）。
- 展示页：P01 不建正式展示页，验证以 Vitest 挂载测试为主；如需人工查看组件，用临时 dev 路由并在报告里写明。
- Pinia：P01 只接入 `createPinia()`（main.ts），stores 在 P02 管理平台框架时建立。
- ECharts / Axios / Playwright：P01 不需要，未安装；需要时在对应阶段按基线引入。
- `@` 路径别名：P01 未配（不改 vite.config.ts）；导入用相对路径。
