/** Software-only fixtures. These invented references are never native qualification or formal Run evidence. */
import type { ActorAssetRecord } from './assetTypes'
import type { NativeAssetCatalog } from './nativeAssets'

export function nativeCatalogFixture(): NativeAssetCatalog {
  const sourceSha256 = '1'.repeat(64), opendriveSha256 = '2'.repeat(64), worldId = '101', mapName = 'SoftwareFixture/Town'
  return {
    contractVersion: 'aw-hil.native-asset-catalog/1', sourceSha256, productionAccepted: false,
    source: { schemaVersion: 'aw-hil.official-native-source/1', serverVersion: '1.0', worldId, mapName, opendriveSha256,
      blueprintsSha256: '3'.repeat(64), blueprints: [{ id: 'vehicle.software.fixture' }, { id: 'walker.pedestrian.software' }, { id: 'static.prop.software' }],
      weather: { precipitation: 0, fog_density: 2, sun_altitude_angle: 30, sun_azimuth_angle: 320, wetness: 0, cloudiness: 10, wind_intensity: 5 },
      spawnPoints: [{ index: 7, poseENU: { x: 10, y: 20, z: .4, yawDeg: 35 } }, { index: 9, poseENU: { x: 30, y: 40, z: .5, yawDeg: -20 } }],
      mapActors: [{ nativeActorId: 31, blueprintId: 'traffic.traffic_light', poseENU: { x: 4, y: 5, z: 6, yawDeg: 90 } }],
    },
    assets: [
      { assetId: 'carla-native-' + 'a'.repeat(64), assetVersion: 1, assetDigest: 'a'.repeat(64), blueprintId: 'vehicle.software.fixture', kind: 'vehicle', name: '软件夹具原生车辆', sourceKind: 'blueprint' },
      { assetId: 'carla-native-' + 'b'.repeat(64), assetVersion: 1, assetDigest: 'b'.repeat(64), blueprintId: 'walker.pedestrian.software', kind: 'pedestrian', name: '软件夹具原生行人', sourceKind: 'blueprint' },
      { assetId: 'carla-native-' + 'c'.repeat(64), assetVersion: 1, assetDigest: 'c'.repeat(64), blueprintId: 'traffic.traffic_light', kind: 'traffic-light', name: '软件夹具地图灯', sourceKind: 'map-actor',
        nativeBinding: { schemaVersion: 'aw-hil.native-actor-binding/1', nativeActorId: 31, worldId, nativeMapName: mapName, opendriveSha256 } },
      { assetId: 'carla-native-' + 'e'.repeat(64), assetVersion: 1, assetDigest: 'e'.repeat(64), blueprintId: 'static.prop.software', kind: 'obstacle', name: '软件夹具原生道具', sourceKind: 'blueprint' },
    ],
  }
}

export function customLightFixture(): ActorAssetRecord {
  const dimensions = { lengthM: .3, widthM: .4, heightM: 2 }, sha256 = 'd'.repeat(64)
  return { schemaVersion: 'aw-hil.actor-asset/1', assetId: 'software:unverified-light', version: 3, status: 'active', available: true,
    kind: 'traffic-light', blueprintId: 'traffic.software.custom', name: '软件夹具未验证自制灯', dimensions, physics: [],
    collision: { shape: 'box', dimensions, center: { x: 0, y: 0, z: 1 } }, license: { name: 'software-fixture', reference: 'unit-test-only' },
    source: { fileName: 'software-fixture.glb', origin: 'unit-test-only-not-a-live-asset', sha256 },
    frameDeclaration: { schemaVersion: 'aw-hil.actor-frame/1', glbSha256: sha256, unit: 'm', handedness: 'right', engineVerified: false,
      glb: { forward: [1, 0, 0], left: [0, 1, 0], up: [0, 0, 1], origin: [0, 0, 0] }, collision: { forward: [1, 0, 0], left: [0, 1, 0], up: [0, 0, 1], origin: [0, 0, 0] },
      source: { method: 'manual-review', reference: 'software-only-coordinate-fixture' } },
  }
}

export function nativeCatalogResponse(value: unknown = nativeCatalogFixture()) {
  return new Response(JSON.stringify({ code: 0, data: value }), { headers: { 'Content-Type': 'application/json' } })
}
