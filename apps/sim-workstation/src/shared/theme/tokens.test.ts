import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { themeColors, themeCssVars, themeFontSize, themeRadius, themeSpacing, themeTokens } from './tokens'

// 用 fs 直接读源文件：Vitest 的 `?raw` 导入 CSS 会返回空字符串，不可靠。
// 注意：Vitest 转换后 import.meta.url 不是 file://，故用进程工作目录定位。
const tokensCss = readFileSync(join(process.cwd(), 'src/shared/theme/tokens.css'), 'utf-8')

describe('主题 token（总规格 §4）', () => {
  it('11 个颜色基线与总规格 §4 完全一致', () => {
    expect(themeColors).toEqual({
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
    })
    expect(Object.keys(themeColors)).toHaveLength(11)
  })

  it('语义 token 齐全（间距/圆角/字号）', () => {
    expect(themeSpacing).toEqual({ xs: 4, sm: 8, md: 12, lg: 16, xl: 24 })
    expect(themeRadius).toEqual({ sm: 4, md: 6, lg: 8, xl: 10 })
    expect(themeFontSize).toEqual({ xs: 11, sm: 12, md: 13, lg: 14, xl: 16 })
    expect(themeTokens.colors).toBe(themeColors)
  })

  it('tokens.css 包含全部 11 个颜色变量与对应色值', () => {
    for (const [name, value] of Object.entries(themeColors)) {
      const varName = themeCssVars[name as keyof typeof themeCssVars]
      expect(tokensCss).toContain(varName)
      expect(tokensCss).toContain(value)
    }
  })

  it('tokens.css 覆盖 Element Plus 深色变量（html.dark）', () => {
    expect(tokensCss).toContain('html.dark')
    expect(tokensCss).toContain('--el-color-primary: #3b82f6')
    expect(tokensCss).toContain('--el-color-success: #22c55e')
    expect(tokensCss).toContain('--el-color-danger: #ef4444')
    expect(tokensCss).toContain('--el-bg-color-page: #0b1120')
    expect(tokensCss).toContain('--el-text-color-primary: #f8fafc')
    expect(tokensCss).toContain('--el-border-color: #334155')
  })

  it('tokens.css 只定义变量，不含全局元素选择器', () => {
    // 防止主题文件悄悄改掉现有页面外观：只允许 :root 与 html.dark 两个选择器。
    const withoutComments = tokensCss.replace(/\/\*[\s\S]*?\*\//g, '')
    const selectors = [...withoutComments.matchAll(/([^{}]+)\{/g)].map((m) => m[1].trim())
    expect(selectors).toEqual([':root', 'html.dark'])
  })
})
