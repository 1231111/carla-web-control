

export type ResourceType = 'vehicle' | 'sensor' | 'environment'

export interface ManagedResource {
  id: string; type: ResourceType; name: string; version: number;
  config: Record<string, unknown>;
  /** 能力由后端从真实配置派生，前端只展示（vehicle 模型/尺寸/真实模型；sensor Demo/CARLA 支持；environment 天气/摩擦）。 */
  capabilities: Record<string, unknown>;
  status: string; history: Array<Record<string, unknown>>;
  createdAt: string; updatedAt: string;
}

export interface ResourceDetail extends ManagedResource {
  referenceCount: number;
  referencedBy: Array<{ type: string; id: string; name?: string; case?: number }>;
}

export interface ResourceCreateInput { type: ResourceType; name?: string; config: Record<string, unknown> }

export interface ResourceUpdateInput { name?: string; config?: Record<string, unknown>; expectedVersion?: number }
