import { vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import ExamCenterView from './ExamCenterView.vue'
import { examApi } from '../api/exam'
import type { NativeExamSource, NativeExamAssetCatalog } from '../models/exam'
export const nativeWeatherFixture = { precipitation: 0, fog_density: 2, sun_altitude_angle: 30, sun_azimuth_angle: 320, wetness: 0, cloudiness: 10, wind_intensity: 5 }
// Synthetic server projection shape for software tests; it is not qualification evidence.
export function catalogForSource(source: NativeExamSource): NativeExamAssetCatalog {
  return { contractVersion: 'aw-hil.native-asset-catalog/1', sourceSha256: 'e'.repeat(64), source, productionAccepted: false,
    assets: source.blueprints.filter(row => row.id.startsWith('vehicle.')).map((blueprint, index) => {
      const digest = (index + 1).toString(16).padStart(64, '0')
      return { assetId: 'carla-native-' + digest, assetVersion: 1 as const, assetDigest: digest, blueprintId: blueprint.id, name: '软件规范车辆', kind: 'vehicle' as const, sourceKind: 'blueprint' as const }
    }) }
}

export const catalog = [
  { inputId: 'camera_image', name: '相机', type: 'binary', unit: 'pixel', coordinate: 'sensor', frequencyHz: 20, format: 'bgra8', applicableTypes: ['perception', 'end_to_end'], isGroundTruth: false },
  { inputId: 'gt_objects', name: '目标真值', type: 'ground-truth', unit: 'm', coordinate: 'world', frequencyHz: 20, format: 'gt/1', applicableTypes: [], isGroundTruth: true },
]
export async function page(options: { realReplay?: boolean; objectCenter?: boolean } = {}) {
  vi.mocked(examApi.catalog).mockResolvedValue({ inputs: catalog })
  vi.mocked(examApi.metrics).mockResolvedValue({ metrics: {} })
  vi.mocked(examApi.algorithms).mockResolvedValue({ algorithms: [] })
  vi.mocked(examApi.tasks).mockResolvedValue({ tasks: [] })
  vi.mocked(examApi.scenarios).mockResolvedValue({ scenarios: [] })
  vi.mocked(examApi.officialScenes).mockResolvedValue({ scenarios: [] })
  vi.mocked(examApi.scenarioPreflight).mockImplementation(async (id, version) => ({ contractVersion: 'aw-hil.scene-execution-readiness/1', scenarioId: id, scenarioVersionId: version, readyToFreeze: true, checks: [], productionAccepted: false }))
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/ai-exam', component: ExamCenterView }, { path: '/algorithms', component: { template: '<div />' } }] })
  await router.push('/ai-exam')
  const wrapper = mount(ExamCenterView, { props: { objectCenter: options.objectCenter }, global: { plugins: [router], stubs: { AdminPageContainer: { template: '<main><slot /></main>' }, ...(options.realReplay ? {} : { ExamArchiveReplay: { name: 'ExamArchiveReplay', props: ['runId', 'manifest', 'initialPage'], template: '<section aria-label="封存回放测试容器" />' } }) } } })
  await flushPromises(); return wrapper
}
export type ExamPage = Awaited<ReturnType<typeof page>>
