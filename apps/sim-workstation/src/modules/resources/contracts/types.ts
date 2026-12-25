

export interface Monitoring {
  node: { cpuCount: number | null; memTotalMB: number | null; memAvailableMB: number | null };
  engine: { adapter: string; status: string; connected: boolean; runState: string | null };
  queue: { submittedTestTasks: number; runningTestTasks: number; totalTestTasks: number; legacyTasks: number };
  gpu: { available: boolean; name?: string; memoryTotalMB?: number; memoryUsedMB?: number; utilizationPct?: number; reason?: string };
}
