import assert from 'node:assert/strict'
import fs from 'node:fs'
import { inspectBrakeModule, instantiateBrakeModule, parseBrakeJson, validateBrakeInput, validateBrakeOutput } from './brake-wasm.mjs'

const bytes = fs.readFileSync(new URL('../../../../../apps/sim-workstation/public/contracts/example-brake.wasm', import.meta.url))
const now = Date.now() / 1000
const input = { schemaVersion: 'aw-hil.braking/1.0', requestId: 'request', algorithmVersionId: 'wasm@v1',
  source: { engine: 'carla', gatewayId: 'gateway', worldId: '18446744073709551615', egoId: 34, cameraId: 42, runRecordId: 'run', inputSource: 'native-map-and-actor-ground-truth' },
  frame: 100, simulationTime: 5, observedAt: now, deadlineAt: now + 2, vehicle: { speedMps: 2, positionM: { x: 1, y: 2, z: .2 }, headingDeg: 0 },
  participants: [], trafficLightState: null, candidateControl: { throttle: .2, steer: .01, brake: 0 }, mandatoryBrake: false, braking: null }
assert.equal(inspectBrakeModule(bytes).maximumPages, 16)
const predict = instantiateBrakeModule(bytes)
assert.equal(predict(input).brake, .35)
input.vehicle.speedMps = 0
assert.equal(predict(input).brake, 0)
input.mandatoryBrake = true
const output = predict(input)
assert.equal(output.brake, 1)
assert.throws(() => validateBrakeOutput({ ...output, frame: 99 }, input), /Mismatched/)
assert.throws(() => validateBrakeOutput({ ...output, brake: true }, input), /Invalid/)
assert.throws(() => validateBrakeInput({ ...input, extra: 1 }), /Invalid/)
assert.throws(() => validateBrakeInput({ ...input, deadlineAt: now - 1 }), /deadline/)
assert.throws(() => parseBrakeJson('{"brake":0,"brake":1}'), /duplicate/)
assert.throws(() => parseBrakeJson('{"brake":0,"\\u0062rake":1}'), /duplicate/)
assert.throws(() => parseBrakeJson('{"source":{"egoId":34,"egoId":99}}'), /duplicate/)
assert.deepEqual(parseBrakeJson('{"a":[{"x":"a,b}\\\""}],"b":{"x":2}}'), { a: [{ x: 'a,b}"' }], b: { x: 2 } })
console.log('Portable WASM ABI, actual example, schema/deadline/correlation and duplicate-key checks passed')
