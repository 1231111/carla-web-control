/** Public integration API for dashboard; dependencies are explicit module clients. */
import { composeModuleApi } from '../../../shared/http'
import { api as ownApi } from './client'
import { api as dependency0 } from '../../algorithms/api/client'
import { api as dependency1 } from '../../evaluation/api/client'
import { api as dependency2 } from '../../live-engine/api/client'
import { api as dependency3 } from '../../projects/api/client'
import { api as dependency4 } from '../../requirements/api/client'
import { api as dependency5 } from '../../resource-library/api/client'
import { api as dependency6 } from '../../scenarios/api/client'
import { api as dependency7 } from '../../simulation/api/client'
import { api as dependency8 } from '../../tasks/api/client'

export const api = composeModuleApi(ownApi, dependency0, dependency1, dependency2, dependency3, dependency4, dependency5, dependency6, dependency7, dependency8)
