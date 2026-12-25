/** Public integration API for cloud-control; dependencies are explicit module clients. */
import { composeModuleApi } from '../../../shared/http'
import { api as ownApi } from './client'
import { api as dependency0 } from '../../requirements/api/client'
import { api as dependency1 } from '../../resource-library/api/client'
import { api as dependency2 } from '../../tasks/api/client'

export const api = composeModuleApi(ownApi, dependency0, dependency1, dependency2)
