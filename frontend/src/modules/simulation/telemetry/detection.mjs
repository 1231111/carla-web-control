import { finiteNumber, sensorTiming } from './telemetry.mjs';

const object = value => value && typeof value === 'object' && !Array.isArray(value) ? value : {};
export const DETECTION_LABELS = Object.freeze({ loading: '模型加载中', waiting: '等待检测帧',
  live: '检测更新中', delayed: '检测更新延迟', stale: '检测已停止更新', fault: '检测异常', disabled: '检测已关闭' });

export function normalizeDetection(input, { connected = true, cameraId = null, parentId = null,
    now = performance.now(), receivedAtMs = now } = {}) {
  const detection = object(input);
  const elapsed = Math.max(0, (finiteNumber(now) ?? 0) - (finiteNumber(receivedAtMs) ?? 0));
  const age = finiteNumber(detection.age_ms);
  const ageMs = age !== null && age >= 0 ? age + elapsed : null;
  const width = finiteNumber(detection.image_width), height = finiteNumber(detection.image_height);
  const frame = finiteNumber(detection.image_frame);
  const id = finiteNumber(detection.camera_id), parent = finiteNumber(detection.parent_id);
  const generation = finiteNumber(detection.generation);
  const hasIdentity = [id, parent, generation, frame].every(value => value !== null && value >= 0 && Number.isInteger(value));
  const identityMatches = (cameraId === null || id === cameraId) && (parentId === null || parent === parentId);
  const timing = sensorTiming('camera_detection', { configured_hz: finiteNumber(detection.configured_hz) });
  let status = Object.hasOwn(DETECTION_LABELS, detection.status) ? detection.status : 'waiting';
  let message = typeof detection.message === 'string' ? detection.message : '';
  if (!connected) { status = 'waiting'; message = 'CARLA 未连接'; }
  else if (['live', 'delayed', 'stale'].includes(status) && (detection.source !== 'onnx' || !hasIdentity || !identityMatches ||
      width === null || height === null || width <= 0 || height <= 0 || frame === null || frame < 0 || ageMs === null)) {
    status = 'waiting'; message = identityMatches ? '等待有效模型检测结果' : '检测来源已改变，等待当前相机';
  } else if (['live', 'delayed'].includes(status) && ageMs >= timing.staleAfterMs) {
    status = 'stale'; message = '检测结果已超过停更门槛';
  } else if (status === 'live' && ageMs >= timing.delayedAfterMs) status = 'delayed';
  const hasResult = connected && ['live', 'delayed', 'stale'].includes(status);
  const detections = hasResult && Array.isArray(detection.detections) ? detection.detections.flatMap(value => {
    const item = object(value), confidence = finiteNumber(item.confidence);
    if (typeof item.label !== 'string' || !item.label.trim() || confidence === null || confidence < 0 || confidence > 1 ||
        !Array.isArray(item.bbox) || item.bbox.length !== 4 || item.bbox.some(v => finiteNumber(v) === null)) return [];
    const [left, top, right, bottom] = item.bbox;
    if (right <= left || bottom <= top || right <= 0 || bottom <= 0 || left >= width || top >= height) return [];
    return [{ label: item.label, confidence, classId: finiteNumber(item.class_id),
      bbox: [Math.max(0, left), Math.max(0, top), Math.min(width, right), Math.min(height, bottom)],
      distanceM: finiteNumber(item.distance_m) }];
  }).slice(0, 100) : [];
  return { status, label: DETECTION_LABELS[status], message, ageMs, timing, model: typeof detection.model === 'string' ? detection.model : '—',
    frame: hasResult ? frame : null, cameraId: id, parentId: parent, generation,
    width, height, detections, count: hasResult ? detections.length : null,
    previewWidth: finiteNumber(detection.preview_width) ?? width,
    previewHeight: finiteNumber(detection.preview_height) ?? height,
    inferenceMs: hasResult ? finiteNumber(detection.inference_ms) : null,
    measuredHz: hasResult ? finiteNumber(detection.measured_hz) : null,
    dropped: finiteNumber(detection.dropped),
    previewFrame: hasResult ? finiteNumber(detection.preview_frame) : null,
    previewAvailable: hasResult && detection.preview_available === true,
    drawable: hasResult && status !== 'stale' };
}

export function previewGeometryMatches(detection, naturalWidth, naturalHeight) {
  return Boolean(detection && naturalWidth === detection.previewWidth && naturalHeight === detection.previewHeight &&
    [naturalWidth, naturalHeight, detection.width, detection.height].every(value => finiteNumber(value) !== null && value > 0) &&
    Math.abs(naturalWidth * detection.height - naturalHeight * detection.width) <= Math.max(detection.width, detection.height));
}

// The same cover transform applies to the image and detector's pixel boxes.
export function coverBox(bbox, imageWidth, imageHeight, viewportWidth, viewportHeight) {
  if (![imageWidth, imageHeight, viewportWidth, viewportHeight].every(value => finiteNumber(value) !== null && value > 0) ||
      !Array.isArray(bbox) || bbox.length !== 4 || bbox.some(value => finiteNumber(value) === null)) return null;
  const scale = Math.max(viewportWidth / imageWidth, viewportHeight / imageHeight);
  const offsetX = (viewportWidth - imageWidth * scale) / 2, offsetY = (viewportHeight - imageHeight * scale) / 2;
  const [x1, y1, x2, y2] = bbox;
  const left = Math.max(0, x1 * scale + offsetX), top = Math.max(0, y1 * scale + offsetY);
  const right = Math.min(viewportWidth, x2 * scale + offsetX), bottom = Math.min(viewportHeight, y2 * scale + offsetY);
  return right > left && bottom > top ? { left, top, width: right - left, height: bottom - top } : null;
}

export function canDrawDetectionFrame(detection, displayedFrame, cameraId, parentId) {
  return Boolean(detection?.drawable && detection.frame !== null && detection.frame === displayedFrame &&
    detection.cameraId === cameraId && detection.parentId === parentId);
}
