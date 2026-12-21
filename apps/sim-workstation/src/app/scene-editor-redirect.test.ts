import { describe, expect, it } from 'vitest'
import { sceneEditorExternalUrl } from '../router'
describe('场景编辑独立部署跳转', () => {
  it('未配置用内置页', () => expect(sceneEditorExternalUrl(undefined, {}, '')).toBeNull())
  it('配置后保留 query/hash', () => {
    expect(sceneEditorExternalUrl('http://host:5174', { scenarioId: 'sc-1' }, '#x'))
      .toBe('http://host:5174/?scenarioId=sc-1#x')
  })
})
