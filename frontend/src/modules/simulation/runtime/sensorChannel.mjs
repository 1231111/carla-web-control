// The fast channel carries local measurements only. An older world packet
// must not roll cards back to older frames or a previous camera generation.
import { normalizeDeliveredMessage } from './deliveryAge.mjs';
const finite = value => typeof value === 'number' && Number.isFinite(value);
const worldId = value => typeof value === 'string' && value.length ? value : null;
const vehicleSource = session => session?.active === true && worldId(session.world_id) !== null &&
  Number.isInteger(session.ego_id) && session.ego_id >= 0 ? `${session.world_id}:${session.ego_id}` : null;

function mergeVehicle(current, message, receivedAtMs) {
  const explicitSession = message.sensor_session;
  const previousSource = current?.vehicle?.ego && worldId(current.vehicle.world_id)
    ? `${current.vehicle.world_id}:${current.vehicle.ego.id}` : vehicleSource(current?.session);
  const session = explicitSession ?? current?.session;
  const source = vehicleSource(session);
  const changed = explicitSession && (source !== previousSource || explicitSession.active === false);
  let result = current && Object.hasOwn(current, 'vehicle') ? {
    vehicle: current.vehicle, vehicleReceivedAtMs: current.vehicleReceivedAtMs
  } : {};
  if (changed && Object.hasOwn(result, 'vehicle')) result = { vehicle: null, vehicleReceivedAtMs: receivedAtMs };
  if (!Object.hasOwn(message, 'vehicle_status')) return result;
  const incoming = message.vehicle_status;
  if (!source || !incoming || worldId(incoming.world_id) !== worldId(session.world_id) ||
      (incoming.connected === true && incoming.ego?.id !== session.ego_id) ||
      (incoming.ego != null && incoming.ego.id !== session.ego_id)) return result;
  const freshness = incoming.status_freshness;
  if (!freshness || !Number.isInteger(freshness.sequence) || freshness.sequence < 0) return result;
  const updatedAt = freshness.updated_at;
  const age = freshness.age_ms;
  const measured = finite(updatedAt) && updatedAt >= 0 && finite(age) && age >= 0;
  if (!measured && !['waiting', 'stopped', 'fault'].includes(freshness.state)) return result;
  if (!measured) return { vehicle: incoming, vehicleReceivedAtMs: receivedAtMs };
  const previous = changed ? null : result.vehicle;
  const previousFreshness = previous?.status_freshness;
  if (previousFreshness && finite(previousFreshness.updated_at)) {
    // A newer capture time also permits a collector restart at sequence 1.
    // Identical capture times require the nondecreasing sequence from that run.
    if (updatedAt < previousFreshness.updated_at ||
        (updatedAt === previousFreshness.updated_at && freshness.sequence < previousFreshness.sequence)) return result;
    if (updatedAt === previousFreshness.updated_at && freshness.sequence === previousFreshness.sequence) {
      const elapsed = Math.max(0, receivedAtMs - (result.vehicleReceivedAtMs ?? receivedAtMs));
      const minimumAge = previousFreshness.age_ms + elapsed;
      const nextAge = Math.max(age, finite(minimumAge) ? minimumAge : age);
      const state = nextAge >= 3000 ? 'stale'
        : previousFreshness.state !== 'live' ? previousFreshness.state : freshness.state;
      return { vehicle: { ...previous, connected: incoming.connected,
        status_freshness: { ...freshness, age_ms: nextAge, state } }, vehicleReceivedAtMs: receivedAtMs };
    }
  }
  return { vehicle: incoming, vehicleReceivedAtMs: receivedAtMs };
}

export function mergeSensorChannel(current, message, { receivedAtMs = performance.now() } = {}) {
  message = normalizeDeliveredMessage(message);
  const incoming = message?.sensor_telemetry;
  if (!incoming || typeof incoming !== 'object' || !incoming.sensors) return current;
  const receivedAt = incoming.received_at;
  if (typeof receivedAt !== 'number' || !Number.isFinite(receivedAt)) return current;
  if (current && typeof current.telemetry?.received_at === 'number' && receivedAt < current.telemetry.received_at) return current;
  const sameCamera = current?.session?.camera_id != null &&
    incoming.sensors.camera?.sensor_id === current.session.camera_id;
  const detection = Object.hasOwn(message, 'camera_detection') ? message.camera_detection
    : sameCamera ? current?.detection ?? null : null;
  const session = message.sensor_session ?? (message.connected === false
    ? { active: false, ego_id: null, camera_id: null } : current?.session ?? null);
  const incomingHealth = message.engine_health;
  const validHealth = incomingHealth?.source === 'local_connection_health' &&
    typeof incomingHealth.observed_at === 'number' && Number.isFinite(incomingHealth.observed_at) &&
    worldId(incomingHealth.world_id) !== null && incomingHealth.world_id === session?.world_id;
  const sourceChanged = message.sensor_session && current?.session?.world_id !== session?.world_id;
  const acceptHealth = validHealth && (sourceChanged || !current?.engineHealth ||
    incomingHealth.observed_at > current.engineHealth.observed_at);
  const health = acceptHealth ? { engineHealth: incomingHealth, engineHealthReceivedAtMs: receivedAtMs }
    : sourceChanged ? { engineHealth: null, engineHealthReceivedAtMs: receivedAtMs }
    : current && Object.hasOwn(current, 'engineHealth')
      ? { engineHealth: current.engineHealth, engineHealthReceivedAtMs: current.engineHealthReceivedAtMs } : {};
  return { telemetry: incoming, detection, session, ...health,
    ...mergeVehicle(current, message, finite(receivedAtMs) ? receivedAtMs : performance.now()) };
}
