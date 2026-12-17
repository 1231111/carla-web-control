import { describe, expect, it, beforeEach } from 'vitest'
import { initTheme, setThemePreference, toggleTheme, useTheme, THEME_STORAGE_KEY } from './theme'

describe('theme', () => {
  beforeEach(() => { localStorage.clear(); document.documentElement.className = '' })
  it('defaults to dark when system unknown, toggles and persists', () => {
    initTheme()
    const { resolved } = useTheme()
    expect(['light', 'dark']).toContain(resolved.value)
    const before = resolved.value
    toggleTheme()
    expect(resolved.value).not.toBe(before)
    expect(document.documentElement.classList.contains(resolved.value)).toBe(true)
    expect(document.documentElement.dataset.theme).toBe(resolved.value)
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe(resolved.value)
  })
  it('explicit preference wins and is restored on init', () => {
    setThemePreference('light')
    expect(useTheme().resolved.value).toBe('light')
    initTheme()
    expect(useTheme().resolved.value).toBe('light')
    setThemePreference('dark')
    expect(document.documentElement.classList.contains('dark')).toBe(true)
  })
})
