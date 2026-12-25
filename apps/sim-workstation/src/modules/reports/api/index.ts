/** Public integration API for reports; dependencies are explicit module clients. */
import { composeModuleApi } from '../../../shared/http'
import { api as ownApi } from './client'


export const api = composeModuleApi(ownApi)
