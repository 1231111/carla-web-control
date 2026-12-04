import { engineUi } from '../runtime/engineUi.jsx';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { coverBox, normalizeDetection, previewGeometryMatches } from './detection.mjs';
import { detectionSource, frameStillDrawable, hasPairedImageResult, imageWorldScope,
  LatestDetectionFrameLoader, pairedDetectionHeader, retainedImageSource } from './drivingFrames.mjs';
import './drivingDetection.css';

const ROAD_LABELS = Object.freeze({ person: '行人', bicycle: '自行车', car: '汽车', motorcycle: '摩托车',
  bus: '公交车', truck: '货车', 'traffic light': '交通灯', 'stop sign': '停车标志' });

function decodeImage(url, signal) {
  return new Promise((resolve, reject) => {
    const image = new Image();
    const clean = () => { image.onload = image.onerror = null; signal.removeEventListener('abort', abort); };
    const abort = () => { clean(); image.src = ''; reject(new DOMException('Aborted', 'AbortError')); };
    image.onload = () => { clean(); resolve(image); };
    image.onerror = () => { clean(); reject(new Error('Detection image decoding failed')); };
    signal.addEventListener('abort', abort, { once: true });
    if (signal.aborted) abort(); else image.src = url;
  });
}

async function fetchDetectionFrame(result, imageUrl, signal) {
  const url = `${imageUrl}${imageUrl.includes('?') ? '&' : '?'}frame=${encodeURIComponent(result.frame)}` +
    `&camera_id=${encodeURIComponent(result.cameraId)}&generation=${encodeURIComponent(result.generation)}` +
    `&parent_id=${encodeURIComponent(result.parentId)}&latest=1`;
  const response = await fetch(url, { signal, cache: 'no-store' });
  if (!response.ok) throw new Error(`Detection image HTTP ${response.status}`);
  const receivedAt = performance.now();
  const paired = pairedDetectionHeader(response.headers.get('X-AIStar-Detection'), result, receivedAt);
  const blob = await response.blob();
  if (signal.aborted) throw new DOMException('Aborted', 'AbortError');
  const objectUrl = URL.createObjectURL(blob);
  try {
    const image = await decodeImage(objectUrl, signal);
    if (!previewGeometryMatches(paired || result, image.naturalWidth, image.naturalHeight)) throw new Error('Detection image dimensions do not match');
    return paired ? { url: objectUrl, result: paired, receivedAt } : { url: objectUrl };
  } catch (error) {
    URL.revokeObjectURL(objectUrl);
    throw error;
  }
}

// Full main camera surface: the loaded image owns the exact paired result.
// A newer WS result never re-labels the previously displayed camera frame.
export default function DrivingDetectionView({ detection, connected = false, cameraId = null, parentId = null,
    worldId = null, imageUrl = '/api/camera/detection/frame.jpg', onAvailabilityChange }) {
  const [displayed, setDisplayed] = useState(null);
  const [now, setNow] = useState(() => performance.now());
  const [size, setSize] = useState({ width: 0, height: 0 });
  const receivedAt = useMemo(() => performance.now(), [detection]);
  const result = useMemo(() => normalizeDetection(detection, { connected, cameraId, parentId, now: receivedAt, receivedAtMs: receivedAt }),
    [detection, connected, cameraId, parentId, receivedAt]);
  const mountRef = useRef(null), loaderRef = useRef(null), callbackRef = useRef(onAvailabilityChange);
  callbackRef.current = onAvailabilityChange;
  // A stale measurement is still the same camera. Do not release its image
  // surface (and restart the underlying video decoder) just because it aged.
  const source = retainedImageSource(loaderRef.current?.source ?? detectionSource(displayed?.result), result,
    { cameraId, parentId, disabled: detection?.status === 'disabled' });
  const scope = imageWorldScope(worldId);
  const available = Boolean(displayed && source !== null && detectionSource(displayed.result) === source &&
    (scope === null || displayed.scope === null || displayed.scope === scope));
  const fresh = available && connected && result.status !== 'fault' && frameStillDrawable(displayed, now);

  useEffect(() => {
    const loader = new LatestDetectionFrameLoader({
      load: (value, signal) => fetchDetectionFrame(value, imageUrl, signal),
      publish: setDisplayed,
      release: resource => URL.revokeObjectURL(resource.url),
    });
    loaderRef.current = loader;
    return () => { loader.stop(); if (loaderRef.current === loader) loaderRef.current = null; };
  }, [imageUrl]);
  useEffect(() => {
    const loader = loaderRef.current;
    if (!loader) return;
    loader.setScope(worldId);
    loader.setSource(source);
    if (connected && source && hasPairedImageResult(result) && result.previewAvailable && result.previewFrame === result.frame) {
      loader.submit({ result, receivedAt });
    }
  }, [source, result, receivedAt, imageUrl, connected, worldId]);
  useEffect(() => {
    const timer = window.setInterval(() => { setNow(performance.now()); loaderRef.current?.expire(); }, 100);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(() => { callbackRef.current?.(available); }, [available]);
  useEffect(() => () => callbackRef.current?.(false), []);
  useEffect(() => {
    const element = mountRef.current;
    if (!element) return undefined;
    const update = () => setSize({ width: element.clientWidth, height: element.clientHeight });
    update();
    const observer = new ResizeObserver(update); observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return engineUi(<div ref={mountRef} className="driving-detection-view" data-testid="driving-detection-view"
    data-ready={available} data-fresh={fresh} data-frame={available ? displayed.result.frame : undefined}
    data-camera-id={available ? displayed.result.cameraId : undefined} data-generation={available ? displayed.result.generation : undefined}>
    {available && <>
      <img src={displayed.resource.url} alt="道路目标检测画面" draggable="false" />
      {fresh && displayed.result.detections.filter(item => Object.hasOwn(ROAD_LABELS, item.label)).map((item, index) => {
        const box = coverBox(item.bbox, displayed.result.width, displayed.result.height, size.width, size.height);
        return box ? <div className="driving-detection-box" data-label={item.label} key={`${displayed.result.frame}:${index}`} style={box}>
          <span>{ROAD_LABELS[item.label]} {(item.confidence * 100).toFixed(0)}%</span>
        </div> : null;
      })}
      {!fresh && <span className="driving-detection-stale" role="status">{connected ? '画面暂未更新' : '连接中断 · 保留末次画面'}</span>}
    </>}
  </div>);
}
