/** resources: implementations of this module's existing platform endpoints. */
import { request, registerModuleApi } from '../../../shared/http'
import type { Monitoring } from '../contracts/types'


export const api = registerModuleApi({
  getMonitoring: () => request<Monitoring>('/api/v1/resources/monitoring')
})
