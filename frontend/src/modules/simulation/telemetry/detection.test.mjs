import test from 'node:test';
import assert from 'node:assert/strict';
import { canDrawDetectionFrame, coverBox, normalizeDetection, previewGeometryMatches } from './detection.mjs';

const options = { connected: true, cameraId: 32, parentId: 26, now: 1000, receivedAtMs: 1000 };
const live = (extra = {}) => ({ status: 'live', source: 'onnx', model: 'YOLOX Nano COCO', age_ms: 0,
  image_frame: 100, camera_id: 32, parent_id: 26, generation: 1, image_width: 2560, image_height: 1440,
  inference_ms: 35, configured_hz: 5, measured_hz: 5, preview_available: true, preview_frame: 100,
  detections: [{ label: 'car', class_id: 2, confidence: .8, bbox: [500, 300, 1000, 700], distance_m: null }], ...extra });

test('real ONNX results retain confidence and original image coordinates, without invented distance', () => {
  const result = normalizeDetection(live(), options);
  assert.equal(result.count, 1);
  assert.equal(result.frame, 100);
  assert.equal(result.inferenceMs, 35);
  assert.equal(result.detections[0].confidence, .8);
  assert.deepEqual(result.detections[0].bbox, [500, 300, 1000, 700]);
  assert.equal(result.detections[0].distanceM, null);
});

test('zero detections and model-not-running are different states', () => {
  assert.equal(normalizeDetection(live({ detections: [] }), options).count, 0);
  for (const status of ['waiting', 'loading', 'fault', 'disabled']) {
    const result = normalizeDetection(live({ status }), options);
    assert.equal(result.count, null);
    assert.equal(result.drawable, false);
  }
});

test('identity or geometry mismatch and malformed detections cannot draw boxes', () => {
  for (const value of [live({ source: 'actor_truth' }), live({ camera_id: 99 }), live({ parent_id: 88 }),
    live({ image_width: 0 }), live({ image_frame: null }), live({ age_ms: null }), live({ camera_id: null }),
    live({ parent_id: null }), live({ generation: null }), live({ image_frame: .5 })]) {
    const result = normalizeDetection(value, options);
    assert.equal(result.status, 'waiting');
    assert.equal(result.drawable, false);
  }
  const result = normalizeDetection(live({ detections: [
    { label: 'car', confidence: .8, bbox: [-100, 20, 150, 160] },
    { label: 'car', confidence: 2, bbox: [1, 1, 100, 100] },
    { label: 'car', confidence: .8, bbox: [10, 10, 5, 5] },
    { label: 'car', confidence: .8, bbox: [10000, 10, 11000, 20] },
    { label: '', confidence: .8, bbox: [1, 1, 100, 100] }] }), options);
  assert.equal(result.count, 1);
  assert.deepEqual(result.detections[0].bbox, [0, 20, 150, 160]);
});

test('aged detector results remain inspectable but stop drawing, and disconnect clears them', () => {
  const delayed = normalizeDetection(live({ age_ms: 600 }), options);
  assert.equal(delayed.status, 'delayed');
  const stale = normalizeDetection(live({ age_ms: 2000 }), options);
  assert.equal(stale.status, 'stale');
  assert.equal(stale.count, 1);
  assert.equal(stale.drawable, false);
  const disconnected = normalizeDetection(live(), { ...options, connected: false });
  assert.equal(disconnected.count, null);
  assert.equal(disconnected.drawable, false);
});

test('cover transformation matches cropping for wide and tall viewports', () => {
  assert.deepEqual(coverBox([0, 0, 200, 100], 200, 100, 100, 100), { left: 0, top: 0, width: 100, height: 100 });
  assert.deepEqual(coverBox([50, 25, 150, 75], 200, 100, 100, 100), { left: 0, top: 25, width: 100, height: 50 });
  assert.deepEqual(coverBox([50, 0, 150, 100], 200, 100, 200, 50), { left: 50, top: 0, width: 100, height: 50 });
  assert.equal(coverBox([0, 0, 10, 100], 200, 100, 100, 100), null);
  assert.equal(coverBox([0, 0, 10, 10], 0, 0, 100, 100), null);
});

test('frame drawing requires the exact loaded preview frame and current source', () => {
  const result = normalizeDetection(live(), options);
  assert.equal(canDrawDetectionFrame(result, 100, 32, 26), true);
  assert.equal(canDrawDetectionFrame(result, 101, 32, 26), false);
  assert.equal(canDrawDetectionFrame(result, 100, 33, 26), false);
  assert.equal(canDrawDetectionFrame(result, 100, 32, 27), false);
  assert.equal(canDrawDetectionFrame(result, null, 32, 26), false);
});

test('resized previews keep the original camera aspect ratio and declare actual JPEG dimensions', () => {
  const result = normalizeDetection(live({ preview_width: 1280, preview_height: 720 }), options);
  assert.equal(result.width, 2560);
  assert.equal(previewGeometryMatches(result, 1280, 720), true);
  assert.equal(previewGeometryMatches(result, 2560, 1440), false);
  assert.equal(previewGeometryMatches({ ...result, previewWidth: 640, previewHeight: 480 }, 640, 480), false);
  assert.equal(previewGeometryMatches({ ...result, previewWidth: null }, 1280, 720), false);
});
