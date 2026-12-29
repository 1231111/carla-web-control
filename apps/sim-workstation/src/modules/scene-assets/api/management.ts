/** Centre-owned orchestration over existing owners' public APIs. */
import { api as scenarios } from '../../scenarios/api/index'
import { api as resources } from '../../resource-library/api/index'
import { api as projects } from '../../projects/api/index'
export const sceneAssetManagement = Object.freeze({
  scenario: scenarios.getScenario, projects: projects.listProjects, updateScenario: scenarios.updateScenario,
  resource: resources.getResource, createResource: resources.createResource, updateResource: resources.updateResource,
  deleteResource: resources.deleteResource, exportResource: resources.exportResource, importResource: resources.importResource,
})
