import { describe, expect, it } from 'vitest'
import { SERVICE_DEFINITIONS } from './services'
import { router } from '../../../router'

describe('服务能力入口跟随新中心', () => {
  it('每个操作指向存活页面，不再使用已删除的场景或资源页面', () => {
    const removed = new Set(['/scenarios', '/resource-library', '/vehicles', '/sensors', '/environments'])
    for (const service of SERVICE_DEFINITIONS) {
      for (const path of [service.primaryPath, ...service.operations.map(action => action.actionPath)]) {
        expect(removed.has(path.split('?')[0]), path).toBe(false)
        expect(router.resolve(path).name, path).not.toBe('not-found')
      }
    }
    const scene = SERVICE_DEFINITIONS.find(service => service.id === 'scene-editor')!
    expect(scene.operations.find(action => action.name === '场景生成')!.actionPath)
      .toBe('/scene-assets?source=scenario')
    const simulation = SERVICE_DEFINITIONS.find(service => service.id === 'simulation')!
    expect(simulation.operations.find(action => action.name === '动力学闭环')!.actionPath)
      .toBe('/scene-assets?source=resource&kind=vehicle')
  })
})
