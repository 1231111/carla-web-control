/** Public integration API for closed-loop; dependencies are explicit module clients. */
import { composeModuleApi } from '../../../shared/http'
import { api as ownApi } from './client'
import { api as dependency0 } from '../../cloud-control/api/client'
import { api as dependency1 } from '../../resource-library/api/client'
import { api as dependency2 } from '../../scenarios/api/client'
import { api as dependency3 } from '../../simulation/api/client'

export const api = composeModuleApi(ownApi, dependency0, dependency1, dependency2, dependency3)
