/** Public integration API for tasks; dependencies are explicit module clients. */
import { composeModuleApi } from '../../../shared/http'
import { api as ownApi } from './client'
import { api as dependency0 } from '../../algorithms/api/client'
import { api as dependency1 } from '../../cloud-control/api/client'
import { api as dependency2 } from '../../projects/api/client'
import { api as dependency3 } from '../../resource-library/api/client'
import { api as dependency4 } from '../../scenarios/api/client'

export const api = composeModuleApi(ownApi, dependency0, dependency1, dependency2, dependency3, dependency4)
