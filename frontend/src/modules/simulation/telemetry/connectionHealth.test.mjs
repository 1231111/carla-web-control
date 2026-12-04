import test from 'node:test';
import assert from 'node:assert/strict';
import { connectionObservation, engineConnectionObservation, EngineConnectionStabilizer } from './connectionHealth.mjs';

test('initial and stale observations cannot authorize reconnect or claim live', () => {
  assert.equal(connectionObservation(null).canAutoConnect, false);
  for (const connected of [true, false, null]) {
    for (const state of ['waiting', 'stale', 'error']) {
      const observation = connectionObservation({ connected, status_freshness: { state, age_ms: 4000 } });
      assert.equal(observation.canAutoConnect, false);
      assert.notEqual(observation.className, 'online');
    }
  }
});

test('a frozen fresh status ages locally without changing connection truth', () => {
  const status = { connected: true, status_freshness: { state: 'live', age_ms: 500 } };
  assert.equal(connectionObservation(status, 2499).className, 'online');
  assert.equal(connectionObservation(status, 2500).className, 'degraded');
  assert.equal(status.connected, true);
});

test('only confirmed disconnection allows initial connect, with legacy compatibility', () => {
  for (const freshness of [undefined, { state: 'live', age_ms: 0 }]) {
    assert.equal(connectionObservation({ connected: false, status_freshness: freshness }).canAutoConnect, true);
    assert.equal(connectionObservation({ connected: true, status_freshness: freshness }).className, 'online');
  }
});

test('reachable but stalled or suspect engine is explicit and cannot trigger scene recreation', () => {
  for (const status of ['stalled', 'degraded', 'unhealthy', 'waiting_frame']) {
    const result = connectionObservation({ connected: true, connection_health: { status } });
    assert.equal(result.className, 'degraded');
    assert.equal(result.canAutoConnect, false);
  }
});

const healthyEngine = () => ({ status: 'healthy', connected: true, transport_open: true,
  rpc_age_ms: 1000, frame_age_ms: 2000, rpc_stale_after_ms: 30000, frame_stale_after_ms: 8000 });

test('engine badge uses actual RPC and frame health independently of a slow business snapshot', () => {
  assert.equal(engineConnectionObservation(healthyEngine(), 3500).className, 'online');
  assert.equal(engineConnectionObservation(healthyEngine(), 3500).canAutoConnect, false);
});

test('engine health still ages without packets and reports genuine stalled frames or expired RPC', () => {
  assert.match(engineConnectionObservation(healthyEngine(), 6000).label, /停滞/);
  assert.equal(engineConnectionObservation({ ...healthyEngine(), rpc_age_ms: 29999, frame_age_ms: 0 }, 2).className, 'degraded');
  assert.equal(engineConnectionObservation({ ...healthyEngine(), status: 'degraded' }).className, 'degraded');
});

test('actual disconnect and data-channel failure remain visible without scene recreation', () => {
  assert.equal(engineConnectionObservation({ ...healthyEngine(), transport_open: false }).className, 'offline');
  assert.match(engineConnectionObservation(healthyEngine(), 0, false).label, /通道中断/);
  assert.equal(engineConnectionObservation(healthyEngine(), 0, false).canAutoConnect, false);
});

const observed = (sequence, ok, failures = ok ? 0 : 1, extra = {}) => ({
  world_id: 'a', status: ok ? 'healthy' : 'degraded', connected: true, transport_open: true,
  rpc_observation_sequence: sequence, last_rpc_ok: ok, consecutive_failures: failures,
  rpc_age_ms: 20, frame_age_ms: 30, ...extra
});

test('badge keeps successful connection through one/two genuine failures and changes on the third', () => {
  const machine = new EngineConnectionStabilizer();
  assert.equal(machine.observe(observed(1, true)).className, 'online');
  assert.equal(machine.observe(observed(2, false, 1)).className, 'online');
  assert.equal(machine.observe(observed(3, false, 2)).className, 'online');
  assert.equal(machine.observe(observed(4, false, 3)).className, 'degraded');
});

test('duplicate packets, local elapsed timer ticks and business age do not count as failed observations', () => {
  const machine = new EngineConnectionStabilizer();
  machine.observe(observed(1, true));
  const failure = observed(2, false, 1);
  for (let count = 0; count < 30; count++) {
    assert.equal(machine.observe(failure, { elapsedMs: count * 5000,
      status: { status_freshness: { state: 'stale', age_ms: 100000 } } }).className, 'online');
  }
  assert.equal(machine.failures, 1);
  assert.equal(machine.observe(observed(1, false, 3)).className, 'online', 'older sequence cannot replace the current observation');
});

test('successful new RPC resets failed observations and a changed world returns to first waiting', () => {
  const machine = new EngineConnectionStabilizer();
  machine.observe(observed(1, true)); machine.observe(observed(4, false, 3));
  assert.equal(machine.observe(observed(5, true)).className, 'online');
  assert.equal(machine.failures, 0);
  const waiting = machine.observe(null, { worldId: 'b' });
  assert.equal(waiting.className, 'pending');
  assert.equal(machine.hasSuccess, false);
  assert.equal(machine.observe(observed(6, true), { worldId: 'b' }).className, 'pending', 'wrong-world success is ignored');
});

test('first connection waits before three genuine failures, then reports an exception even without prior success', () => {
  const machine = new EngineConnectionStabilizer();
  assert.equal(machine.observe(null).className, 'pending');
  for (let sequence = 1; sequence <= 2; sequence++) {
    assert.equal(machine.observe(observed(sequence, false, sequence, { connected: false })).className, 'pending');
  }
  for (let count = 0; count < 10; count++) assert.equal(machine.observe(observed(2, false, 2, { connected: false })).className, 'pending');
  assert.equal(machine.observe(observed(3, false, 3, { connected: false })).className, 'degraded');
  assert.equal(machine.observe(observed(5, true)).className, 'online');
});

test('legacy backend uses its genuine consecutive_failures counter without counting repeated deliveries', () => {
  const machine = new EngineConnectionStabilizer();
  const legacy = { status: 'healthy', connected: true, transport_open: true, consecutive_failures: 0, failure_threshold: 3 };
  machine.observe(legacy, { worldId: 'a' });
  for (let count = 0; count < 10; count++) assert.equal(machine.observe({ ...legacy, status: 'degraded', consecutive_failures: 2 }).className, 'online');
  assert.equal(machine.observe({ ...legacy, status: 'unhealthy', consecutive_failures: 3 }).className, 'degraded');
  assert.equal(machine.observe(legacy).className, 'online');
});

test('socket state alone cannot invent three engine failures and raw diagnostics remain inspectable', () => {
  const machine = new EngineConnectionStabilizer();
  machine.observe(observed(1, true));
  const actual = observed(2, false, 1, { last_error: 'raw RPC error' });
  for (let count = 0; count < 10; count++) assert.equal(machine.observe(actual, { channelConnected: false }).className, 'online');
  const failed = machine.observe(observed(4, false, 3), { channelConnected: false });
  assert.match(failed.label, /数据通道中断/);
  const diagnostic = machine.observe(observed(5, true), { channelConnected: true });
  assert.match(diagnostic.detail, /连续失败 0\/3/);
});

test('neutral connection labels contain no engine brand', () => {
  const machine = new EngineConnectionStabilizer();
  for (const value of [null, observed(1, true), observed(4, false, 3)]) {
    assert.doesNotMatch(machine.observe(value).label, /carla/i);
  }
});
