/** Public integration API for resource-library; dependencies are explicit module clients. */
import { composeModuleApi } from '../../../shared/http'
import { api as ownApi } from './client'


export const api = composeModuleApi(ownApi)
/** Reusable read-only renderer; consumers need not reach into private views. */
export { default as VehiclePhysicsDetail } from '../views/VehiclePhysicsDetail.vue'
export { resourceCapabilitySummary } from '../stores/resourceLibrary'
