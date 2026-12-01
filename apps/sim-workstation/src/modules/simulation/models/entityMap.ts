/**
 * src/modules/simulation/models/entityMap.ts — P04 实体 ID 映射。
 *
 * 业务与渲染分离：渲染对象（Group/Mesh）只挂 userData.entityId，
 * 业务实体（自车/NPC）由本映射表反查。渲染层订阅业务模型变化，
 * 不得把业务数据只存在 Three.js 对象里。
 */
import type * as THREE from 'three'

/** 给渲染对象打实体标签（只打根节点，解析时向上找最近的标签）。 */
export function tagEntity(obj: THREE.Object3D, entityId: string): void {
  obj.userData.entityId = entityId
}

export class EntityMap {
  private byId = new Map<string, THREE.Object3D>()

  register(entityId: string, obj: THREE.Object3D): void {
    this.byId.set(entityId, obj)
  }

  unregister(entityId: string): void {
    this.byId.delete(entityId)
  }

  getObject(entityId: string): THREE.Object3D | undefined {
    return this.byId.get(entityId)
  }

  /**
   * 从渲染对象反查业务实体：沿父链向上找最近的 userData.entityId。
   * 无标签（道路/建筑/树/辅助线等）返回 null，表示未命中业务实体。
   */
  resolve(obj: THREE.Object3D | null | undefined): string | null {
    let cur: THREE.Object3D | null = obj ?? null
    while (cur) {
      const id = (cur.userData as { entityId?: unknown } | undefined)?.entityId
      if (typeof id === 'string' && id.length > 0) return id
      cur = cur.parent
    }
    return null
  }

  clear(): void {
    this.byId.clear()
  }

  get size(): number {
    return this.byId.size
  }
}
