/** Public integration API for evaluation; dependencies are explicit module clients. */
import { composeModuleApi } from '../../../shared/http'
import { api as ownApi } from './client'
import { api as dependency0 } from '../../data-center/api/client'
import { api as dependency1 } from '../../tasks/api/client'

export const api = composeModuleApi(ownApi, dependency0, dependency1)
