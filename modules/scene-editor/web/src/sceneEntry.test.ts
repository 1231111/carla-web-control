import { describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { sceneEditorRoutes, sceneEntryTarget } from './sceneEntry'

describe('独立场景编辑入口', () => {
  it('根入口保留场景、精确版本、附加参数和锚点进入新编排页', async () => {
    const router = createRouter({ history: createMemoryHistory(), routes: sceneEditorRoutes() })
    await router.push('/?scenarioId=sc-1&versionId=v-2&tag=a&tag=b#frame-4')
    expect(router.currentRoute.value.name).toBe('scene-compose')
    expect(router.currentRoute.value.fullPath).toBe('/compose?scenarioId=sc-1&versionId=v-2&tag=a&tag=b#frame-4')
    expect(sceneEntryTarget(router.currentRoute.value.fullPath.split('?')[1].split('#')[0])).toEqual({ id: 'sc-1', versionId: 'v-2' })
  })

  it('旧画布只在明确旧入口，未知地址显示不存在，不退回旧画布', () => {
    const router = createRouter({ history: createMemoryHistory(), routes: sceneEditorRoutes() })
    expect(router.resolve('/canvas-legacy').name).toBe('scene-canvas-legacy')
    expect(router.resolve('/missing-page').name).toBe('scene-not-found')
    expect(router.resolve('/compose').name).toBe('scene-compose')
  })

  it('场景库链接选择草稿或精确历史，无编号保持空白', () => {
    expect(sceneEntryTarget('')).toBeNull()
    expect(sceneEntryTarget('?panel=replay')).toBeNull()
    expect(sceneEntryTarget('?scenarioId=sc-1')).toEqual({ id: 'sc-1' })
    expect(sceneEntryTarget('?scenarioId=sc-1&versionId=version-2')).toEqual({ id: 'sc-1', versionId: 'version-2' })
  })

  it('重复、空、越界、路径、版本无场景等链接明确拒绝', () => {
    for (const search of ['?scenarioId=a&scenarioId=b', '?scenarioId=a&versionId=v&versionId=v', '?scenarioId=', '?scenarioId=a&versionId=', '?versionId=v', '?scenarioId=../x', '?scenarioId=a%2Fb', '?scenarioId=%20a', '?scenarioId=' + 'x'.repeat(129)]) {
      expect(() => sceneEntryTarget(search), search).toThrow('未打开场景')
    }
  })
})
