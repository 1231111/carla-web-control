"""Latest-only camera inference in a separate process, with exact source guards.

The backend imports only the standard library here. Model/numpy/ONNX imports
and all preprocessing/inference/JPEG work live in camera_worker.py.
"""
from __future__ import annotations

from collections import deque
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import sysconfig
import threading
import time

if __package__:
    from .model_profiles import get_model_profile, validate_intra_op_threads
else:
    from model_profiles import get_model_profile, validate_intra_op_threads

# Retain the explicit Nano baseline for saved-image callers/tests. The main
# application selects yolox_s through its model_profile argument.
DEFAULT_MODEL = get_model_profile('yolox_nano').path
MODEL_SHA256 = get_model_profile('yolox_nano').sha256
PREVIEW_CACHE_SIZE = 12
PREVIEW_MAX_AGE = 2.0


def _read_exact(stream, count):
    if count <= 0:
        return b''
    first = stream.read(count)
    if not first:
        raise EOFError('Camera inference process closed its output')
    # Buffered process pipes normally return the entire payload at once. Keep
    # that bytes object instead of copying every raw BGRA frame twice.
    if len(first) == count:
        return first
    chunks = bytearray(first)
    while len(chunks) < count:
        part = stream.read(count - len(chunks))
        if not part:
            raise EOFError('Camera inference process closed its output')
        chunks.extend(part)
    return bytes(chunks)


def _read_packet(stream):
    length = struct.unpack('<I', _read_exact(stream, 4))[0]
    if not 0 < length <= 1024 * 1024:
        raise ValueError('Invalid inference result header length')
    header = json.loads(_read_exact(stream, length))
    payload_size = header.get('payload_bytes', 0)
    if not isinstance(payload_size, int) or not 0 <= payload_size <= 8 * 1024 * 1024:
        raise ValueError('Invalid preview payload length')
    return header, _read_exact(stream, payload_size)


def _process_call(process, callback, timeout):
    """A stalled native worker cannot leave a permanent silent wait."""
    timed_out = threading.Event()
    def expire():
        timed_out.set()
        if process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
    timer = threading.Timer(timeout, expire)
    timer.daemon = True
    timer.start()
    try:
        packet = callback()
        if timed_out.is_set():
            raise TimeoutError('Camera inference worker exceeded its response deadline')
        return packet
    except (EOFError, OSError):
        if timed_out.is_set():
            raise TimeoutError('Camera inference worker exceeded its response deadline') from None
        raise
    finally:
        timer.cancel()


def _receive_packet(process, timeout):
    return _process_call(process, lambda: _read_packet(process.stdout), timeout)


def _exchange_packet(process, header, raw, timeout=10.):
    """Deadline covers pipe write as well as native model/read waiting."""
    def exchange():
        body = json.dumps(header, allow_nan=False, separators=(',', ':')).encode('utf-8')
        process.stdin.write(struct.pack('<I', len(body)) + body)
        process.stdin.write(raw)
        process.stdin.flush()
        return _read_packet(process.stdout)
    return _process_call(process, exchange, timeout)


def _worker_launch(worker, model, model_profile=None, intra_op_threads=1):
    # Windows venv python.exe is a launcher which spawns its base Python.
    # Killing that launcher does not reliably kill the process holding the
    # pipe handles. Launch the base interpreter directly and explicitly expose
    # this venv's installed wheels instead, so terminate targets the owner.
    interpreter = getattr(sys, '_base_executable', None) or sys.executable
    environment = os.environ.copy()
    library = sysconfig.get_paths()['purelib']
    previous = environment.get('PYTHONPATH')
    environment['PYTHONPATH'] = library + (os.pathsep + previous if previous else '')
    environment['PYTHONUNBUFFERED'] = '1'
    command = [interpreter, '-u', str(worker), str(model)]
    if model_profile is not None:
        command.extend((model_profile, str(validate_intra_op_threads(intra_op_threads))))
    return command, environment


def _validate_worker_ready(ready, profile, intra_op_threads=1):
    if ready.get('type') != 'ready':
        raise RuntimeError(ready.get('error') or 'Camera model did not initialize')
    for key, expected in profile.metadata(intra_op_threads=intra_op_threads).items():
        if ready.get(key) != expected:
            raise ValueError(f'Camera worker {key} does not match selected model profile')


class CameraDetector:
    def __init__(self, model_path=None, *, model_profile='yolox_nano', intra_op_threads=1, max_hz=5.0, clock=time.time, monotonic=time.monotonic):
        self.model_profile = get_model_profile(model_profile)
        self.intra_op_threads = validate_intra_op_threads(intra_op_threads)
        self.model_path = Path(model_path if model_path is not None else self.model_profile.path).resolve()
        self.max_hz = max(.1, min(5., float(max_hz)))
        self._clock, self._monotonic = clock, monotonic
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = self._process = None
        self._source = None
        self._exclusion_geometry = None
        self._geometry_version = 0
        self._pending = None
        self._last_submitted = None
        self._last_input_frame = None
        self._result = None
        self._result_at = None
        self._preview = deque(maxlen=PREVIEW_CACHE_SIZE)
        self._arrivals = deque(maxlen=32)
        self._status = 'disabled'
        self._error = None
        self._dropped = 0
        self._input_skipped = 0
        self._startup_at = None

    def start(self):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop.clear(); self._wake.clear()
            self._status, self._error = 'loading', None
            self._startup_at = self._monotonic()
            self._thread = threading.Thread(target=self._run, daemon=True, name='camera-inference-dispatch')
            self._thread.start()
            return True

    def set_source(self, source):
        source = tuple(source) if source is not None else None
        if source is not None and (len(source) < 3 or any(not isinstance(v, int) or isinstance(v, bool) for v in source[:3])):
            raise ValueError('Camera source requires sensor, parent and generation integer IDs')
        with self._lock:
            if source == self._source:
                return
            self._source = source
            self._exclusion_geometry = None
            self._geometry_version += 1
            self._pending = self._result = self._result_at = self._last_submitted = None
            self._last_input_frame = None
            self._preview.clear(); self._arrivals.clear()
            self._dropped = self._input_skipped = 0
            if self._status not in {'loading', 'fault'}:
                self._status = 'waiting' if source is not None else 'disabled'

    def set_exclusion_geometry(self, source, geometry):
        """Bind measured rigid ego geometry once, outside image callbacks."""
        source = tuple(source) if source is not None else None
        with self._lock:
            if source is None or source != self._source:
                return False
            if not isinstance(geometry, dict) or tuple(geometry.get('source') or ()) != source:
                return False
            if geometry == self._exclusion_geometry:
                return True
            self._exclusion_geometry = deepcopy(geometry)
            self._geometry_version += 1
            self._pending = self._result = self._result_at = self._last_submitted = None
            self._preview.clear()
            return True

    def submit(self, raw_bgra, width, height, frame, measurement_time, source):
        source = tuple(source) if source is not None else None
        now = self._monotonic()
        with self._lock:
            if not self._admit(source, width, height, frame, measurement_time, now):
                return False
        try:
            if not isinstance(raw_bgra, (bytes, bytearray, memoryview)) or len(raw_bgra) != width * height * 4:
                return False
        except Exception:
            return False
        return self._enqueue(raw_bgra, width, height, frame, measurement_time, source, now)

    def submit_image(self, image, source):
        """Reject by source/rate/frame before touching CARLA's large raw-data property."""
        source = tuple(source) if source is not None else None
        now = self._monotonic()
        width, height = getattr(image, 'width', None), getattr(image, 'height', None)
        frame, measurement_time = getattr(image, 'frame', None), getattr(image, 'timestamp', None)
        with self._lock:
            if not self._admit(source, width, height, frame, measurement_time, now):
                return False
        try:
            raw_bgra = image.raw_data  # One property read after the admission gate.
            if not isinstance(raw_bgra, (bytes, bytearray, memoryview)) or len(raw_bgra) != width * height * 4:
                return False
        except Exception:
            with self._lock:
                if frame == self._last_input_frame:
                    self._last_input_frame = None
                    self._last_submitted = None
            return False
        return self._enqueue(raw_bgra, width, height, frame, measurement_time, source, now)

    def _admit(self, source, width, height, frame, measurement_time, now):
        if self._stop.is_set() or source is None or source != self._source or self._status in {'disabled', 'fault'}:
            return False
        if self._last_submitted is not None and now - self._last_submitted < 1.0 / self.max_hz:
            self._input_skipped += 1
            return False
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in (width, height, frame)) or width <= 0 or height <= 0 or frame < 0:
            return False
        if width * height * 4 > 64 * 1024 * 1024:
            return False
        if self._last_input_frame is not None and frame <= self._last_input_frame:
            return False
        if measurement_time is not None and (not isinstance(measurement_time, (int, float)) or not math.isfinite(measurement_time)):
            return False
        self._last_submitted = now
        self._last_input_frame = frame
        return True

    def _enqueue(self, raw_bgra, width, height, frame, measurement_time, source, now):
        raw = bytes(raw_bgra)  # One bounded ownership copy only after admission.
        packet = {'raw': raw, 'width': width, 'height': height, 'frame': frame,
                  'measurement_time': measurement_time, 'source': source,
                  'submitted_at': self._clock(), '_monotonic': now}
        with self._lock:
            if source != self._source or self._stop.is_set() or frame != self._last_input_frame:
                return False
            if self._pending is not None:
                self._dropped += 1
            packet['ego_exclusion'] = deepcopy(self._exclusion_geometry)
            packet['geometry_version'] = self._geometry_version
            self._pending = packet
            self._wake.set()
            return True

    def _publish(self, header, preview):
        source = tuple(header.get('source') or ())
        now = self._monotonic()
        with self._lock:
            if self._stop.is_set() or source != self._source:
                return False
            if 'geometry_version' in header and header['geometry_version'] != self._geometry_version:
                return False
            if self._result is not None and header['image_frame'] <= self._result['image_frame']:
                return False
            self._result = {key: value for key, value in header.items() if key not in {'type', 'source', 'payload_bytes'}}
            self._result.update(camera_id=source[0], parent_id=source[1], generation=source[2],
                                received_at=header['submitted_at'], completed_at=self._clock(),
                                source='onnx', **self.model_profile.metadata(intra_op_threads=self.intra_op_threads))
            self._result_at = now
            self._arrivals.append(now)
            self._prune_previews(now)
            if preview:
                self._preview.append((header['image_frame'], source, preview, now))
            self._status, self._error = 'live', None
            return True

    def _run(self):
        process = None
        try:
            import hashlib
            if hashlib.sha256(self.model_path.read_bytes()).hexdigest() != self.model_profile.sha256:
                raise ValueError('Camera model SHA-256 does not match the selected pinned artifact')
            worker = Path(__file__).with_name('camera_worker.py')
            command, environment = _worker_launch(worker, self.model_path, self.model_profile.key, self.intra_op_threads)
            process = subprocess.Popen(command, env=environment,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)
            with self._lock:
                self._process = process
                if self._stop.is_set():
                    return
            ready, _ = _receive_packet(process, 20.)
            _validate_worker_ready(ready, self.model_profile, self.intra_op_threads)
            with self._lock:
                self._status = 'waiting' if self._source is not None else 'disabled'
            while not self._stop.is_set():
                self._wake.wait(.25)
                with self._lock:
                    packet, self._pending = self._pending, None
                    self._wake.clear()
                if packet is None:
                    continue
                with self._lock:
                    if packet['source'] != self._source:
                        continue
                header = {key: value for key, value in packet.items() if key not in {'raw', '_monotonic'}}
                header['payload_bytes'] = len(packet['raw'])
                result, preview = _exchange_packet(process, header, packet['raw'], 10.)
                if result.get('type') != 'result':
                    raise RuntimeError(result.get('error') or 'Camera inference failed')
                result['input_age_ms'] = round(max(0., self._monotonic() - packet['_monotonic']) * 1000, 2)
                self._publish(result, preview)
        except Exception as exc:
            with self._lock:
                if not self._stop.is_set():
                    self._status, self._error = 'fault', str(exc)
                    self._result = self._result_at = None
                    self._preview.clear()
        finally:
            if process is not None:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        process.kill(); process.wait(timeout=1)
                for stream in (process.stdin, process.stdout):
                    if stream is not None:
                        stream.close()
            with self._lock:
                self._process = None

    def snapshot(self, *, session_only=False):
        with self._lock:
            self._prune_previews(self._monotonic())
            if session_only:
                # EngineSessionService publishes detector timing, not the detections.
                result = {key: self._result[key] for key in ("inference_ms", "input_age_ms")
                          if self._result is not None and key in self._result}
            else:
                result = deepcopy(self._result) if self._result is not None else {}
            age = max(0., self._monotonic() - self._result_at) * 1000 if self._result_at is not None else None
            if age is not None:
                age += result.get('input_age_ms', 0.)
            status = self._status
            period_ms = 1000 / self.max_hz
            delayed_after_ms = max(3 * period_ms, 500.)
            stale_after_ms = max(10 * period_ms, 1500.)
            if status == 'live' and age is not None:
                status = 'stale' if age >= stale_after_ms else 'delayed' if age >= delayed_after_ms else 'live'
            source = self._source
            span = self._arrivals[-1] - self._arrivals[0] if len(self._arrivals) > 1 else 0
            result.update(status=status, source='onnx', **self.model_profile.metadata(intra_op_threads=self.intra_op_threads),
                age_ms=round(age, 1) if age is not None else None,
                measured_hz=round((len(self._arrivals) - 1) / span, 2) if span > 0 else None,
                configured_hz=self.max_hz, dropped=self._dropped, input_skipped=self._input_skipped,
                detections=result.get('detections', []), error=self._error,
                camera_id=source[0] if source else None, parent_id=source[1] if source else None,
                generation=source[2] if source else None, image_frame=result.get('image_frame'),
                image_width=result.get('image_width'), image_height=result.get('image_height'),
                received_at=result.get('received_at'), measurement_time=result.get('measurement_time'),
                inference_ms=result.get('inference_ms'), preview_available=bool(self._preview),
                preview_frame=result.get('image_frame') if self._preview else None,
                ego_exclusion=result.get('ego_exclusion') or {
                    'status': (self._exclusion_geometry or {}).get('status', 'unavailable'),
                    'reason': (self._exclusion_geometry or {}).get('reason', 'source-bound rigid ego geometry is unavailable'),
                    'excluded_count': 0})
            return result

    def frame_packet(self, frame=None, *, camera_id, generation, parent_id=None, latest=False):
        """Read one exact image/result pair without a WS-to-HTTP frame race.

        Only the current result has matching detection metadata. A retained
        older JPEG remains accessible through preview(), but cannot be paired
        with newer boxes here. This operation only reads local bounded state.
        """
        with self._lock:
            result = self.snapshot()
            if self._source is None or result.get('camera_id') != camera_id or result.get('generation') != generation:
                return result, None
            if parent_id is not None and result.get('parent_id') != parent_id:
                return result, None
            selected_frame = result.get('image_frame') if latest else frame
            if (not isinstance(selected_frame, int) or isinstance(selected_frame, bool) or
                    selected_frame < 0 or selected_frame != result.get('image_frame')):
                return result, None
            jpeg = self.preview(selected_frame, camera_id=camera_id, generation=generation)
            return result, jpeg

    def preview(self, frame=None, *, camera_id=None, generation=None):
        with self._lock:
            self._prune_previews(self._monotonic())
            if not self._preview or self._source is None:
                return None
            if camera_id is not None and self._source[0] != camera_id:
                return None
            if generation is not None and self._source[2] != generation:
                return None
            for image_frame, source, jpeg, _ in reversed(self._preview):
                if source == self._source and (frame is None or frame == image_frame):
                    return jpeg
            return None

    def _prune_previews(self, now):
        # Keep the same two-second horizon as the detector's stop threshold.
        # A sub-second cache can expire between a WS summary and its HTTP
        # request under the existing point-cloud load. This is bounded image
        # retention, never a queue to play back; the client still rejects stale
        # measurements using input age and never substitutes another frame.
        while self._preview and now - self._preview[0][3] > PREVIEW_MAX_AGE:
            self._preview.popleft()

    def stop(self, timeout=2.0):
        self._stop.set(); self._wake.set()
        with self._lock:
            process, thread = self._process, self._thread
            self._source = self._pending = self._result = self._result_at = None
            self._exclusion_geometry = None
            self._geometry_version += 1
            self._preview.clear(); self._arrivals.clear()
            self._status = 'disabled'
        if process is not None and process.poll() is None:
            process.terminate()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0., timeout))
        return thread is None or not thread.is_alive()
