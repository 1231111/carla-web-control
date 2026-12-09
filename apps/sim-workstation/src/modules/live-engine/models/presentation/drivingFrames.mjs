// The image and its detector result travel together. Newer results replace
// one pending request, without cancelling the download currently in flight.
import { normalizeDetection } from './detection.mjs';

export function detectionSource(result) {
  const ids = [result?.cameraId, result?.parentId, result?.generation];
  return ids.every(value => Number.isInteger(value) && value >= 0) ? ids.join(':') : null;
}

export function retainedImageSource(previousSource, result, { cameraId = null, parentId = null, disabled = false } = {}) {
  if (disabled || result?.status === 'disabled') return null;
  const known = value => Number.isInteger(value) && value >= 0;
  const candidate = detectionSource(result);
  if (candidate && (!known(cameraId) || cameraId === result.cameraId) &&
      (!known(parentId) || parentId === result.parentId)) return candidate;
  const previous = typeof previousSource === 'string' ? previousSource.split(':').map(Number) : [];
  if (previous.length !== 3 || previous.some(value => !known(value))) return null;
  if ((known(cameraId) && cameraId !== previous[0]) || (known(parentId) && parentId !== previous[1])) return null;
  // A transport gap can temporarily omit source metadata. Only explicit
  // different identity is evidence that the retained image belongs elsewhere.
  return previousSource;
}

export function imageWorldScope(worldId) {
  return typeof worldId === 'string' && worldId.trim() ? worldId :
    typeof worldId === 'number' && Number.isFinite(worldId) ? String(worldId) : null;
}

export function hasPairedImageResult(result) {
  return Boolean(detectionSource(result) && Number.isInteger(result.frame) && result.frame >= 0 &&
    Number.isFinite(result.ageMs) && result.ageMs >= 0 &&
    (result.drawable || result.status === 'stale'));
}

export function pairedDetectionHeader(encoded, requested, receivedAt) {
  if (!encoded) return null; // Older exact-frame responses have no metadata.
  if (typeof encoded !== 'string' || encoded.length > 1024 * 1024) throw new Error('Invalid paired detection metadata');
  let input;
  try {
    const bytes = Uint8Array.from(atob(encoded), char => char.charCodeAt(0));
    input = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
  } catch {
    throw new Error('Invalid paired detection metadata');
  }
  const result = normalizeDetection(input, { connected: true, cameraId: requested.cameraId,
    parentId: requested.parentId, now: receivedAt, receivedAtMs: receivedAt });
  if (!hasPairedImageResult(result) || detectionSource(result) !== detectionSource(requested) ||
      result.frame < requested.frame || !result.previewAvailable || result.previewFrame !== result.frame) {
    throw new Error('Paired detection response source or frame does not match');
  }
  return result;
}

export function frameStillDrawable(item, now) {
  const result = item?.result;
  return Boolean(result?.drawable && Number.isFinite(result.ageMs) &&
    result.ageMs + Math.max(0, now - item.receivedAt) < result.timing.staleAfterMs);
}

export class LatestDetectionFrameLoader {
  constructor({ load, publish, release, onError = () => {}, onBusy = () => {}, clock = () => performance.now() }) {
    Object.assign(this, { load, publish, release, onError, onBusy, clock });
    this.source = null;
    this.scope = null;
    this.version = 0;
    this.lastFrame = -1;
    this.pending = this.inFlight = this.displayed = null;
  }

  setScope(worldId) {
    const scope = imageWorldScope(worldId);
    if (scope === null || scope === this.scope) return;
    const changed = this.scope !== null;
    this.scope = scope;
    if (changed) this.setSource(null);
  }

  setSource(source) {
    if (this.source === source) return;
    this.pause();
    this.source = source;
    this.lastFrame = -1;
    this.clearDisplay();
  }

  pause() {
    this.version += 1;
    this.pending = null;
    if (this.inFlight) this.inFlight.controller.abort();
    this.inFlight = null;
    this.lastFrame = this.displayed?.result.frame ?? -1;
    this.onBusy(false);
  }

  clearDisplay() {
    const previous = this.displayed;
    this.displayed = null;
    this.publish(null);
    if (previous) this.release(previous.resource);
  }

  expire() {
    // Age controls detection boxes, not ownership of the last real image.
    // Keeping the decoded surface prevents live-video remount/black flashes
    // while the next same-source image is delayed or fails to download.
    return Boolean(this.displayed && !frameStillDrawable(this.displayed, this.clock()));
  }

  submit(item) {
    const source = detectionSource(item.result);
    if (!source || !hasPairedImageResult(item.result)) return;
    this.setSource(source);
    if (!Number.isInteger(item.result.frame) || item.result.frame <= this.lastFrame) return;
    this.lastFrame = item.result.frame;
    this.pending = item;
    this.pump();
  }

  async pump() {
    if (this.inFlight || !this.pending || this.source === null) return;
    const item = this.pending;
    this.pending = null;
    const operation = { controller: new AbortController(), version: this.version, source: this.source, scope: this.scope };
    this.inFlight = operation;
    this.onBusy(true);
    let resource;
    try {
      resource = await this.load(item.result, operation.controller.signal);
      const paired = resource.result ? { result: resource.result, receivedAt: resource.receivedAt } : item;
      if (operation.controller.signal.aborted || operation.version !== this.version ||
          operation.source !== this.source || detectionSource(paired.result) !== operation.source ||
          !Number.isFinite(paired.receivedAt) || paired.result.frame < item.result.frame ||
          !hasPairedImageResult(paired.result)) {
        this.release(resource);
        resource = null;
        return;
      }
      this.lastFrame = Math.max(this.lastFrame, paired.result.frame);
      if (this.pending && this.pending.result.frame <= paired.result.frame) this.pending = null;
      const previous = this.displayed;
      this.displayed = { ...paired, resource, scope: operation.scope };
      this.publish(this.displayed);
      if (previous) this.release(previous.resource);
    } catch (error) {
      if (resource) this.release(resource);
      if (!operation.controller.signal.aborted && operation.version === this.version) this.onError(error);
    } finally {
      if (this.inFlight === operation) {
        this.inFlight = null;
        this.pump();
        if (!this.inFlight) this.onBusy(false);
      }
    }
  }

  stop() {
    this.setSource(null);
  }
}
