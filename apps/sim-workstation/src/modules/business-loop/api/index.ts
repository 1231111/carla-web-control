/** Public integration API for business-loop; dependencies are explicit module clients. */
import { composeModuleApi } from '../../../shared/http'
import { api as ownApi } from './client'
import { api as dependency0 } from '../../projects/api/client'

export const api = composeModuleApi(ownApi, dependency0)
