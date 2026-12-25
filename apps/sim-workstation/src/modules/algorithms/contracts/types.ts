

export type AlgorithmType = 'perception' | 'planning' | 'control' | 'end_to_end' | 'other'

export type AlgorithmProtocol = 'process' | 'http' | 'grpc' | 'ros2' | 'mcp' | 'none'

export type AlgorithmHealth = 'unverified' | 'not_connected' | 'contract_valid' | 'failed'

export interface Algorithm {
  id: string; name: string; type: AlgorithmType; protocol: AlgorithmProtocol;
  version: number; contract: Record<string, Record<string, unknown>>;
  params: Record<string, unknown>; environment: Record<string, unknown>;
  status: string; health: AlgorithmHealth;
  healthDetail: { checks: Array<{ name: string; passed: boolean; detail: string }>; checkedAt: string } | null;
  history: Array<Record<string, unknown>>;
  createdAt: string; updatedAt: string;
}

export interface AlgorithmCreateInput {
  name?: string; type?: AlgorithmType; protocol?: AlgorithmProtocol;
  contract: Record<string, Record<string, unknown>>;
  params?: Record<string, unknown>; environment?: Record<string, unknown>;
}

export interface AlgorithmUpdateInput {
  expectedVersion?: number;
  name?: string; type?: AlgorithmType; protocol?: AlgorithmProtocol;
  contract?: Record<string, Record<string, unknown>>;
  params?: Record<string, unknown>; environment?: Record<string, unknown>;
}
