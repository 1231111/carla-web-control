import { afterEach, describe, expect, it, vi } from 'vitest'
import { api as legacyApi } from '../../api'
import { api as projectsApi } from '../../modules/projects/api'
import { api as projectsClient } from '../../modules/projects/api/client'
import { api as scenariosApi } from '../../modules/scenarios/api'

afterEach(() => vi.restoreAllMocks())

describe('module API compatibility', () => {
  it('preserves one request seam for existing root imports and module callers', async () => {
    const project = { id: 'project', code: 'P', name: 'Project', status: 'active',
      createdAt: '2026-12-24', updatedAt: '2026-12-24' }
    const observed = vi.spyOn(legacyApi, 'listProjects').mockResolvedValue({ projects: [project] })
    await expect(projectsApi.listProjects()).resolves.toEqual({ projects: [project] })
    expect(observed).toHaveBeenCalledOnce()
    expect(projectsClient.listProjects).toBe(legacyApi.listProjects)
  })

  it('allows a module spy to intercept a legacy caller without duplicating endpoint implementations', async () => {
    const observed = vi.spyOn(scenariosApi, 'listScenarios').mockResolvedValue({ scenarios: [] })
    await expect(legacyApi.listScenarios()).resolves.toEqual({ scenarios: [] })
    expect(observed).toHaveBeenCalledOnce()
  })
})
