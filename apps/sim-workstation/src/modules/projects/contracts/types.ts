

export interface Project {
  id: string; code: string; name: string; description?: string;
  status: string; createdAt: string; updatedAt: string;
}

export interface ProjectDetail extends Project {
  scenarioCount: number; testPlanCount: number; testTaskCount: number;
}

export interface ProjectCreateInput { code?: string; name?: string; description?: string }

export interface ProjectUpdateInput { name?: string; description?: string }
