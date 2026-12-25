import type { SceneSnapshot } from '../../simulation/models/scene'

export interface ScenarioSummary {
  id: string; name: string; category: string; tags: string[];
  version: number; engine: string;
  map: { mapId: string };
  environment: { weather: string; roadFriction: number };
  createdAt: string; updatedAt: string;
  /** P16：§11 扩展——所属项目（null = 未分配）、项目内唯一编码、状态、引用资源。 */
  projectId?: string | null;
  code?: string;
  status?: string;
  resourceIds?: string[];
  snapshotSchemaVersion?: string;
}

export interface ScenarioCreateInput {
  name: string; category?: string; tags?: string[];
  engine?: string; map?: { mapId: string };
  environment?: { weather: string; roadFriction: number };
  snapshot?: SceneSnapshot;
  /** P16：归属项目 / 编码 / 状态 / 引用资源（创建时可选）。 */
  projectId?: string | null; code?: string; status?: string; resourceIds?: string[];
}

export type ScenarioUpdateInput = Partial<Omit<ScenarioCreateInput, 'name'>> & { name?: string }

export interface ScenarioDetail extends ScenarioSummary {
  snapshot: SceneSnapshot;
  currentVersionId: string | null;
}

export interface NativeScenarioCapture extends Omit<ScenarioDetail, 'snapshot'> {
  snapshot: { schemaVersion: 'carla-native-bind-existing/1.0'; [key: string]: unknown };
}

export interface StandardSceneFile {
  id: string; fileName: string; format: 'OpenDRIVE' | 'OpenSCENARIO'; revision: string; bytes: number;
  mapReference: string | null; roads: number; junctions: number; entities: number; stories: number;
}

export interface OpenDriveLoadReceipt {
  requestId: string; operationId: string | number | null; sha256: string;
  status: 'pending' | 'running' | 'succeeded' | 'rejected' | 'unknown';
  code: string | null;
  world: { worldId: string; mapName: string; opendriveSha256: string } | null;
}
