import { engineUi } from '../runtime/engineUi.jsx';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { EngineConnectionStabilizer } from './connectionHealth.mjs';

export default function ConnectionBadge({ status, health, healthReceivedAtMs, channelConnected = true, worldId = null }) {
  const receivedAt = useMemo(() => performance.now(), [status]);
  const [now, setNow] = useState(() => performance.now());
  const stabilizer = useRef(null);
  if (!stabilizer.current) stabilizer.current = new EngineConnectionStabilizer();
  useEffect(() => {
    const timer = window.setInterval(() => setNow(performance.now()), 500);
    return () => window.clearInterval(timer);
  }, []);
  const observation = stabilizer.current.observe(health ?? status?.connection_health,
    { worldId, status, channelConnected, elapsedMs: now - (health ? healthReceivedAtMs ?? receivedAt : receivedAt) });
  return engineUi(<span className={`conn ${observation.className}`} title={observation.detail}>{observation.label}</span>);
}
