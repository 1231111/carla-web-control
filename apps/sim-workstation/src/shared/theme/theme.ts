import { ref, type Ref } from 'vue'

/** 平台亮/暗双主题：偏好 system|light|dark，本地记忆；无偏好时跟随系统，系统未知默认暗色。 */
export type ThemePreference = 'system' | 'light' | 'dark'
export type ResolvedTheme = 'light' | 'dark'

export const THEME_STORAGE_KEY = 'aw-theme-preference'

const preference: Ref<ThemePreference> = ref('system')
const resolved: Ref<ResolvedTheme> = ref('dark')
let media: MediaQueryList | undefined
let listening = false

function systemTheme(): ResolvedTheme {
  try {
    return window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
  } catch { return 'dark' }
}

export function resolveTheme(pref: ThemePreference): ResolvedTheme {
  return pref === 'system' ? systemTheme() : pref
}

function apply() {
  resolved.value = resolveTheme(preference.value)
  const root = document.documentElement
  root.classList.toggle('dark', resolved.value === 'dark')
  root.classList.toggle('light', resolved.value === 'light')
  root.dataset.theme = resolved.value
  root.style.colorScheme = resolved.value
}

export function initTheme() {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY)
    if (saved === 'light' || saved === 'dark' || saved === 'system') preference.value = saved
  } catch { /* 存储不可用时跟随系统 */ }
  apply()
  if (!listening) {
    listening = true
    try {
      media = window.matchMedia?.('(prefers-color-scheme: light)')
      media?.addEventListener?.('change', () => { if (preference.value === 'system') apply() })
    } catch { /* 无媒体查询时保持默认暗色 */ }
  }
  return resolved.value
}

export function setThemePreference(pref: ThemePreference) {
  preference.value = pref
  try { localStorage.setItem(THEME_STORAGE_KEY, pref) } catch { /* 忽略 */ }
  apply()
}

/** 顶栏切换：在亮/暗之间切换并记忆为显式偏好。 */
export function toggleTheme() {
  setThemePreference(resolved.value === 'dark' ? 'light' : 'dark')
}

export function useTheme() {
  return { preference, resolved, toggleTheme, setThemePreference }
}
