import { describe, expect, it } from 'vitest'
import { legacyEditorUrl } from './legacyEditor'

describe('旧版场景编辑入口', () => {
  it('仅使用配置的主站源，保留重复参数、编码和锚点', () => {
    const search = '?scenarioId=a%2Fb&tag=a&tag=b&to=https%3A%2F%2Fother.invalid'
    const hash = '#camera%203'
    const url = legacyEditorUrl('https://platform.example:8443/old?unused=1#old', { search, hash })
    expect(url).toBe('https://platform.example:8443/scenario-editor/legacy' + search + hash)
  })

  it('未带参数时指向固定兼容路径', () => {
    expect(legacyEditorUrl('http://localhost:5173', { search: '', hash: '' }))
      .toBe('http://localhost:5173/scenario-editor/legacy')
  })

  it.each([undefined, '', '  ', '/workstation', '//example.org', 'http://', 'javascript:alert(1)',
    'ftp://example.org', 'https://user:password@example.org'])('拒绝缺失或无效的主站地址 %s', base => {
    expect(legacyEditorUrl(base, { search: '?scenarioId=abc', hash: '#details' })).toBeNull()
  })
})
