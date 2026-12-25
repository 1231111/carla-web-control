/** requirements: implementations of this module's existing platform endpoints. */
import { boundedRequest, registerModuleApi } from '../../../shared/http'
import { parseRegistry } from '../models/capabilityRegistry'

export const api = registerModuleApi({
  capabilityRegistry: async (signal?: AbortSignal) =>
    parseRegistry(await boundedRequest<unknown>('/api/v1/capability-registry', { cache: 'no-store' }, signal))
})
