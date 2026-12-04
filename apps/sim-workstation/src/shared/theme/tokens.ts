/**
 * src/shared/theme/tokens.ts — P01 设计系统：主题 token 的类型化导出。
 *
 * 本文件是 tokens.css 的类型化镜像（供代码、文档与测试引用），
 * 运行时以 tokens.css 的 CSS 变量为准；两者必须保持一致。
 * 颜色值与总规格 §4 的 11 个颜色基线完全一致（小写十六进制）。
 */

/** 11 个颜色基线（总规格 §4）。 */
export const themeColors = {
  background: '#0b1120',
  panel: '#111827',
  panelSecondary: '#1e293b',
  border: '#334155',
  textPrimary: '#f8fafc',
  textSecondary: '#94a3b8',
  primary: '#3b82f6',
  success: '#22c55e',
  warning: '#f59e0b',
  danger: '#ef4444',
  info: '#38bdf8',
} as const

export type ThemeColorName = keyof typeof themeColors

/** 间距 token（px 数值；CSS 中对应 --aw-space-*）。 */
export const themeSpacing = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
} as const

/** 圆角 token（px 数值；CSS 中对应 --aw-radius-*）。 */
export const themeRadius = {
  sm: 4,
  md: 6,
  lg: 8,
  xl: 10,
} as const

/** 字号 token（px 数值；CSS 中对应 --aw-font-size-*）。 */
export const themeFontSize = {
  xs: 11,
  sm: 12,
  md: 13,
  lg: 14,
  xl: 16,
} as const

/** 全部 token 的汇总导出（文档与测试用）。 */
export const themeTokens = {
  colors: themeColors,
  spacing: themeSpacing,
  radius: themeRadius,
  fontSize: themeFontSize,
} as const

/** CSS 变量名（与 tokens.css 一一对应）。 */
export const themeCssVars = {
  background: '--aw-color-background',
  panel: '--aw-color-panel',
  panelSecondary: '--aw-color-panel-secondary',
  border: '--aw-color-border',
  textPrimary: '--aw-color-text-primary',
  textSecondary: '--aw-color-text-secondary',
  primary: '--aw-color-primary',
  success: '--aw-color-success',
  warning: '--aw-color-warning',
  danger: '--aw-color-danger',
  info: '--aw-color-info',
} as const satisfies Record<ThemeColorName, string>
