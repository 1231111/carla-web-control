// Cache age is an observation of the backend, not permission to recreate a world.
export function engineConnectionObservation(health, elapsedMs = 0, channelConnected = true) {
  const base = { canAutoConnect: false };
  if (!channelConnected) return { ...base, className: 'degraded', label: '◌ 数据通道中断',
    detail: '数据通道尚未恢复，保留当前场景与末次读数' };
  const elapsed = Number.isFinite(elapsedMs) ? Math.max(0, elapsedMs) : 0;
  const aged = value => typeof value === 'number' && Number.isFinite(value) ? Math.max(0, value) + elapsed : null;
  const rpcAge = aged(health.rpc_age_ms), frameAge = aged(health.frame_age_ms);
  const rpcLimit = health.rpc_stale_after_ms ?? 30000, frameLimit = health.frame_stale_after_ms ?? 8000;
  if (health.transport_open === false || health.status === 'disconnected') {
    return { ...base, className: 'offline', label: '○ 未连接仿真引擎', detail: health.last_error || '最近健康观测确认引擎不可达' };
  }
  if (rpcAge === null || ['waiting', 'waiting_frame'].includes(health.status)) {
    return { ...base, className: 'pending', label: '◌ 等待引擎核验', detail: '等待真实 RPC 和世界帧观测' };
  }
  if (health.connected !== true || rpcAge >= rpcLimit || ['unhealthy', 'degraded'].includes(health.status)) {
    return { ...base, className: 'degraded', label: '◌ 引擎连接待核验', detail: health.last_error || 'RPC 健康观测延迟或连续失败，保留当前场景' };
  }
  if (frameAge === null || frameAge >= frameLimit || health.status === 'stalled') {
    return { ...base, className: 'degraded', label: '◌ 世界帧已停滞', detail: '连接仍存在，但世界帧未及时推进' };
  }
  return { ...base, className: 'online', label: '● 已连接仿真引擎',
    detail: 'TCP/RPC 与世界帧最近观测正常；业务状态快照和传感器各自判断更新延迟' };
}

export function connectionObservation(status, elapsedMs = 0) {
  const freshness = status?.status_freshness;
  const age = typeof freshness?.age_ms === 'number' ? freshness.age_ms + Math.max(0, elapsedMs) : null;
  if (freshness?.state === 'waiting' || status?.connected == null) {
    return { className: 'pending', label: '◌ 等待引擎状态', detail: '等待后台采集首次真实状态', canAutoConnect: false };
  }
  if (freshness && (freshness.state !== 'live' || age === null || age >= 3000)) {
    return { className: 'degraded', label: '◌ 引擎状态待更新', detail: freshness.last_error || '状态观测已过期，保留当前场景，后台正在核验连接', canAutoConnect: false };
  }
  const health = status?.connection_health;
  if (health && ['degraded', 'stalled', 'unhealthy', 'waiting_frame', 'waiting'].includes(health.status)) {
    return { className: 'degraded', label: health.status === 'stalled' ? '◌ 世界帧已停滞' : '◌ 引擎健康待核验',
      detail: health.last_error || 'TCP、RPC 与世界帧分别核验；保留当前场景等待恢复', canAutoConnect: false };
  }
  return status.connected
    ? { className: 'online', label: '● 已连接仿真引擎', detail: '最近一次状态采集确认已连接', canAutoConnect: false }
    : { className: 'offline', label: '○ 未连接', detail: '最近一次状态采集确认未连接', canAutoConnect: true };
}

// UI hysteresis is tied to backend RPC observations, never paint/timer ticks.
// Raw age/frame/channel diagnostics remain available immediately in the title.
export class EngineConnectionStabilizer {
  constructor() { this.reset(null); }

  reset(worldId) {
    this.worldId = worldId;
    this.lastSequence = null;
    this.failures = 0;
    this.hasSuccess = false;
  }

  observe(health, { worldId = null, elapsedMs = 0, channelConnected = true, status = null } = {}) {
    const knownWorld = worldId ?? health?.world_id ?? null;
    if (knownWorld !== null && this.worldId !== null && String(knownWorld) !== String(this.worldId)) this.reset(knownWorld);
    else if (knownWorld !== null) this.worldId = knownWorld;
    const validWorld = health?.world_id == null || knownWorld === null || String(health.world_id) === String(knownWorld);
    const raw = validWorld ? health : null;
    const count = Number.isInteger(raw?.consecutive_failures) && raw.consecutive_failures >= 0 ? raw.consecutive_failures : null;
    const sequence = Number.isInteger(raw?.rpc_observation_sequence) && raw.rpc_observation_sequence >= 0 ? raw.rpc_observation_sequence : null;
    const isNew = sequence === null || this.lastSequence === null || sequence > this.lastSequence;
    if (raw && isNew) {
      const succeeded = raw.last_rpc_ok === true || (raw.last_rpc_ok == null && raw.connected === true &&
        count !== null && count === 0 && ['healthy', 'waiting_frame', 'stalled'].includes(raw.status));
      if (succeeded) { this.hasSuccess = true; this.failures = 0; }
      else if (count !== null) this.failures = count;
      else if (sequence !== null && raw.last_rpc_ok === false) this.failures++;
      // Legacy healthy snapshots have no explicit last_rpc_ok. Their verified
      // connected flag is evidence of a success, unlike business snapshot age.
      if (raw.last_rpc_ok == null && raw.connected === true && ['healthy', 'waiting_frame', 'stalled'].includes(raw.status)) this.hasSuccess = true;
      if (sequence !== null) this.lastSequence = sequence;
    }
    const age = value => typeof value === 'number' && Number.isFinite(value)
      ? Math.max(0, value + Math.max(0, elapsedMs)) : null;
    const detail = [
      `RPC状态：${raw?.status ?? '等待真实连接观测'}；连续失败 ${this.failures}/3；观测序号 ${this.lastSequence ?? '旧版计数'}`,
      `RPC观测年龄 ${age(raw?.rpc_age_ms) ?? '未知'} ms；世界帧年龄 ${age(raw?.frame_age_ms) ?? '未知'} ms`,
      channelConnected ? '数据通道已连接' : '数据通道暂未恢复，尚不据此重复累计引擎失败',
      status?.status_freshness ? `业务快照状态：${status.status_freshness.state}，年龄 ${status.status_freshness.age_ms ?? '未知'} ms` : '',
      raw?.last_error || (!validWorld ? '连接健康来源与当前世界不匹配' : '')
    ].filter(Boolean).join('\n');
    if (!this.hasSuccess && this.failures < 3) return { className: 'pending', label: '◌ 等待引擎连接', detail, canAutoConnect: false };
    if (this.failures >= 3) return { className: channelConnected && raw?.transport_open === false ? 'offline' : 'degraded',
      label: !channelConnected ? '◌ 数据通道中断' : '◌ 仿真引擎连接异常', detail, canAutoConnect: false };
    return { className: 'online', label: '● 已连接仿真引擎', detail, canAutoConnect: false };
  }
}
