/**
 * src/modules/workstation/models/scene.ts — P03 场景保存服务，P12 接通真实快照。
 * 把当前场景编辑态 + 完整快照写入后端 /api/v1/scenarios（文件 JSON 持久存储）。
 * 已保存过的场景再次保存走 PUT 更新工作草稿（版本号由后端维护）；
 * 另存为走 POST 新建（新 id、新名称、版本 v1）。
 */
import { api } from '../../../api'
import type { ScenarioSummary } from '../../../api'
import type { SceneEditState } from '../../simulation/models/types'
import type { SceneSnapshot } from '../../simulation/models/scene'

export async function saveScene(
  edit: SceneEditState,
  engine: 'DEMO' | 'CARLA',
  savedScenarioId: string | null,
  snapshot?: SceneSnapshot,
): Promise<ScenarioSummary> {
  const input = {
    name: edit.name,
    category: 'urban',
    tags: ['workstation'],
    engine,
    map: { mapId: edit.mapId },
    environment: { weather: edit.environment.weather, roadFriction: edit.environment.friction },
    // P12：快照随保存一起下发（P06–P11 的全部草稿已合并进快照）；
    // 不传快照时后端保留已有快照（兼容旧调用）。
    ...(snapshot ? { snapshot } : {}),
  }
  if (savedScenarioId) return api.updateScenario(savedScenarioId, input)
  return api.createScenario(input)
}
