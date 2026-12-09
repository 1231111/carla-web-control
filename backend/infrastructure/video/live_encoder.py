"""Stdlib-only latest-frame bridge to the isolated live encoding process."""
from __future__ import annotations

import asyncio
from collections import deque
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import threading
import time

from ..perception.camera_detector import _worker_launch, _read_packet, _receive_packet, _process_call


class SharedCameraImage:
    """Lazy per-callback raw view shared by detector and live-video admission."""
    def __init__(self, image):
        self._image, self._raw = image, None
        self.raw_read_ms = 0.
        self.width, self.height = image.width, image.height
        self.frame, self.timestamp = image.frame, getattr(image, 'timestamp', None)

    @property
    def raw_data(self):
        if self._raw is None:
            started = time.perf_counter()
            self._raw = self._image.raw_data
            self.raw_read_ms = (time.perf_counter()-started)*1000
        return self._raw


class LiveVideoEncoder:
    def __init__(self, *, on_result=None, clock=time.perf_counter, timeout=10., worker_command=None):
        self._clock, self._timeout = clock, timeout
        self._on_result, self._worker_command = on_result, worker_command
        self._lock = threading.RLock()
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread = self._process = None
        self._in_flight = False
        self._source = self._pending = self._result = None
        self._jpeg = None
        self._revision = 0
        self._tokens, self._next_token = {}, 0
        self._snapshot_token = None
        self._snapshot_until = 0.
        self._snapshot_waiters = {}
        self._admission_slot = self._last_admitted = self._last_frame = None
        self._dropped = self._skipped = self._encoded = 0
        self._slow_subscribers = 0
        self._metrics, self._samples = {}, {}
        self._arrivals = deque(maxlen=64)
        self._status, self._error = 'idle', None

    def _demand(self):
        return {kind: any(item['kind'] == kind for item in self._tokens.values()) for kind in ('mjpg','h264')}

    def start(self):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop.clear()
            self._error = None
            self._thread = threading.Thread(target=self._run, daemon=True, name='live-video-dispatch')
            self._thread.start()
            return True

    @staticmethod
    def _terminate(process):
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass

    def set_source(self, source):
        source = tuple(source) if source is not None else None
        if source is not None and (len(source) < 3 or any(type(v) is not int for v in source[:3])):
            raise ValueError('Live video requires camera/parent/generation integer identity')
        with self._lock:
            if source == self._source:
                return
            if self._snapshot_token is not None:
                self.unsubscribe(self._snapshot_token)
                self._snapshot_token = None
            self._source = source
            self._revision += 1
            self._pending = self._result = self._jpeg = None
            self._admission_slot = self._last_admitted = self._last_frame = None
            self._arrivals.clear()
            for item in self._tokens.values():
                item['chunks'].clear()
                item['awaiting_keyframe'] = True
            self._status, self._error = 'waiting' if source else 'idle', None
            self._notify_snapshot_waiters()
            process = self._process
            self._wake.set()
        self._terminate(process)

    def subscribe(self, kind):
        if kind not in ('mjpg', 'h264'):
            raise ValueError('Unsupported live-video subscription')
        with self._lock:
            before = self._demand()
            self._next_token += 1
            token = self._next_token
            self._tokens[token] = {'kind': kind, 'chunks': deque(maxlen=8), 'awaiting_keyframe': True, 'error': None}
            if before != self._demand():
                self._revision += 1
                self._pending = None
                self._admission_slot = self._last_admitted = None
                if not any(before.values()) and self._status == 'fault':
                    self._status,self._error = 'waiting',None
            self._wake.set()
            return token

    def unsubscribe(self, token):
        with self._lock:
            before = self._demand()
            self._tokens.pop(token, None)
            demand = self._demand()
            if demand != before:
                self._revision += 1
                self._pending = None
                self._admission_slot = self._last_admitted = None
            process = self._process if not any(demand.values()) else None
            if process is not None:
                self._status = 'idle'
            self._wake.set()
        self._terminate(process)

    def jpeg(self):
        with self._lock:
            return self._jpeg

    def snapshot_jpeg(self, source):
        """Request frames from the existing listener; keep one short shared encoder lease."""
        with self._lock:
            if source != self._source or self._stop.is_set():
                return None
            now = self._clock()
            if self._snapshot_token is None:
                self._snapshot_token = self.subscribe('mjpg')
            self._snapshot_until = now + 2.
            result = self._result
            if (self._jpeg is None or not result or not result.get('jpeg_bytes')
                    or result['revision'] != self._revision
                    or now - result['received_at_mono'] >= 2.):
                return None
            return result['frame'], self._jpeg

    def h264_chunk(self, token):
        with self._lock:
            item = self._tokens.get(token)
            if item and item['error']:
                raise RuntimeError(item['error'])
            return item['chunks'].popleft() if item and item['kind'] == 'h264' and item['chunks'] else None

    def _notify_snapshot_waiters(self):
        # The publisher and ASGI requests run on different threads.
        for event, loop in self._snapshot_waiters.items():
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError:
                pass  # The server loop has shut down.
        self._snapshot_waiters.clear()

    async def wait_snapshot_jpeg(self, source, after_frame, wait_ms):
        """Wait for a newer encoded image with a bounded number of observers."""
        with self._lock:
            packet = self.snapshot_jpeg(source)
            if packet and (after_frame is None or packet[0] > after_frame):
                return packet
            if source != self._source or self._stop.is_set() or len(self._snapshot_waiters) >= 16:
                return None
            event = asyncio.Event()
            self._snapshot_waiters[event] = asyncio.get_running_loop()
        try:
            await asyncio.wait_for(event.wait(), timeout=min(wait_ms, 250) / 1000)
        except TimeoutError:
            pass
        finally:
            with self._lock:
                self._snapshot_waiters.pop(event, None)
        packet = self.snapshot_jpeg(source)
        return packet if packet and (after_frame is None or packet[0] > after_frame) else None

    def is_current(self, source, revision, frame):
        with self._lock:
            return (tuple(source) == self._source and revision == self._revision and
                    self._result is not None and self._result['frame'] == frame)

    def record_metrics(self, **metrics):
        with self._lock:
            for key, value in metrics.items():
                if isinstance(value, (int,float)) and math.isfinite(value) and value >= 0:
                    self._metrics[key] = round(value, 3)
                    self._samples.setdefault(key, deque(maxlen=128)).append(value)

    def submit_image(self, image, source, config, fault=None):
        source = tuple(source) if source is not None else None
        now = self._clock()
        width, height, frame = image.width, image.height, image.frame
        fps = config.get('fps', 15)
        quality = config.get('quality', 90)
        if not isinstance(fps,(int,float)) or not math.isfinite(fps) or fps <= 0:
            return False
        if type(quality) is not int or not 1 <= quality <= 100:
            return False
        with self._lock:
            demand = self._demand()
            if (self._stop.is_set() or source is None or source != self._source or
                    self._status == 'fault' or not any(demand.values())):
                return False
            if (not all(type(v) is int for v in (width,height,frame)) or width <= 0 or height <= 0 or
                    width*height*4 > 64*1024*1024 or frame < 0 or
                    (self._last_frame is not None and frame <= self._last_frame)):
                return False
            # Keep the nominal sampling phase across small callback jitter. Timing
            # the full period from each actual arrival can discard every other frame.
            period = 1. / fps
            slot = self._admission_slot
            if slot is not None:
                if now < slot + period * .9 or now - self._last_admitted < period * .5:
                    self._skipped += 1
                    return False
            # Drop missed slots after a stall; there is no catch-up backlog.
            self._admission_slot = now if slot is None or now >= slot + 2 * period else slot + period
            revision = self._revision
            self._last_admitted, self._last_frame = now, frame
        raw_started = self._clock()
        try:
            raw = image.raw_data
            raw_done = self._clock()
            if not isinstance(raw,(bytes,bytearray,memoryview)) or len(raw) != width*height*4:
                return False
            raw = bytes(raw)
        except Exception as exc:
            with self._lock:
                self._error = f'Live-video input unavailable: {exc}'
            return False
        owned = self._clock()
        self.record_metrics(raw_read_ms=(raw_done-raw_started)*1000, ownership_ms=(owned-raw_done)*1000,
                            camera_raw_ms=getattr(image,'raw_read_ms',(raw_done-raw_started)*1000))
        packet = {'source': source, 'revision': revision, 'frame': frame, 'width': width, 'height': height,
                  'measurement_time': getattr(image,'timestamp',None), 'config': {'fps': fps,'quality': quality},
                  'fault': deepcopy(fault or {}), 'demand': demand, 'raw': raw, 'admitted_at': now}
        with self._lock:
            if revision != self._revision or source != self._source or self._stop.is_set() or frame != self._last_frame:
                return False
            if self._pending is not None:
                self._dropped += 1
            self._pending = packet
            self._wake.set()
            return True

    def _exchange(self, process, packet):
        header = {k:v for k,v in packet.items() if k not in ('raw','admitted_at')}
        header['payload_bytes'] = len(packet['raw'])
        def exchange():
            started = self._clock()
            body = json.dumps(header, ensure_ascii=False, allow_nan=False, separators=(',',':')).encode('utf-8')
            process.stdin.write(struct.pack('<I',len(body))+body)
            process.stdin.write(packet['raw']); process.stdin.flush()
            written = self._clock()
            result,payload = _read_packet(process.stdout)
            done = self._clock()
            self.record_metrics(ipc_write_ms=(written-started)*1000, ipc_wait_read_ms=(done-written)*1000,
                                ipc_roundtrip_ms=(done-started)*1000)
            return result,payload
        return _process_call(process,exchange,self._timeout)

    def _publish(self, packet, result, payload):
        with self._lock:
            if (self._stop.is_set() or packet['source'] != self._source or packet['revision'] != self._revision or
                    tuple(result.get('source') or ()) != self._source or result.get('revision') != self._revision or
                    result.get('frame') != packet['frame']):
                return False
            if result.get('dropped'):
                self._dropped += 1
                return False
            jpeg_size, h264_size = result.get('jpeg_bytes'), result.get('h264_bytes')
            if (type(jpeg_size) is not int or type(h264_size) is not int or jpeg_size < 0 or h264_size < 0 or
                    jpeg_size+h264_size != len(payload)):
                raise ValueError('Live-video output payload does not match declared JPEG/H264 lengths')
            if self._result is not None and result['frame'] <= self._result['frame']:
                return False
            if jpeg_size:
                self._jpeg = payload[:jpeg_size]
            if h264_size:
                chunk = payload[jpeg_size:]
                for item in self._tokens.values():
                    if item['kind'] != 'h264' or item['error']:
                        continue
                    if item['awaiting_keyframe']:
                        if not result.get('h264_keyframe'):
                            continue
                        item['awaiting_keyframe'] = False
                    if len(item['chunks']) == item['chunks'].maxlen:
                        item['error'] = 'H264 subscriber is too slow; reconnect to a new keyframe'
                        item['chunks'].clear()
                        self._slow_subscribers += 1
                    else:
                        item['chunks'].append(chunk)
            self._result = {k:v for k,v in result.items() if k not in ('payload_bytes','type')}
            self._result['received_at_mono'] = packet['admitted_at']
            self._arrivals.append(self._clock())
            span = self._arrivals[-1]-self._arrivals[0] if len(self._arrivals)>1 else 0
            self._result['measured_hz'] = (len(self._arrivals)-1)/span if span>0 else None
            self._encoded += 1
            self._status, self._error = 'live', result.get('h264_error')
            if jpeg_size:
                self._notify_snapshot_waiters()
            self.record_metrics(**(result.get('metrics') or {}), input_to_publish_ms=(self._clock()-packet['admitted_at'])*1000)
            publication,jpeg = deepcopy(self._result),self._jpeg
        # App publication may acquire its own frame lock. No ASGI cache reader
        # should wait on that app lock while owning the encoder cache lock.
        if self._on_result is not None:
            self._on_result(publication,jpeg)
        return True

    @staticmethod
    def _dispose(process):
        if process is None:
            return
        LiveVideoEncoder._terminate(process)
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait(timeout=1)
        for stream in (process.stdin,process.stdout):
            if stream is not None:
                stream.close()

    def _run(self):
        process = None
        try:
            while not self._stop.is_set():
                self._wake.wait(.1)
                with self._lock:
                    if self._snapshot_token is not None and self._clock() >= self._snapshot_until:
                        self.unsubscribe(self._snapshot_token)
                        self._snapshot_token = None
                    packet,self._pending = self._pending,None
                    self._wake.clear()
                if packet is None:
                    if process is not None and process.poll() is not None:
                        self._dispose(process); process = None
                        with self._lock:
                            self._process = None
                    continue
                with self._lock:
                    self._in_flight = True
                try:
                    if process is None or process.poll() is not None:
                        self._dispose(process)
                        worker = Path(__file__).with_name('video_worker.py')
                        command,environment = _worker_launch(worker,os.getpid())
                        if self._worker_command is not None:
                            command = self._worker_command
                        process = subprocess.Popen(command,env=environment,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
                        with self._lock:
                            self._process = process
                            invalidated = self._stop.is_set() or packet['revision'] != self._revision
                        if invalidated:
                            self._dispose(process); process = None
                            with self._lock:
                                self._process = None
                            continue
                        ready,_ = _receive_packet(process, self._timeout)
                        if ready.get('type') != 'ready' or ready.get('pid') != process.pid:
                            raise RuntimeError('Live encoder worker identity/startup failed')
                    with self._lock:
                        if packet['source'] != self._source or packet['revision'] != self._revision:
                            continue
                    self.record_metrics(queue_wait_ms=(self._clock()-packet['admitted_at'])*1000)
                    result,payload = self._exchange(process,packet)
                    if result.get('type') != 'result':
                        raise RuntimeError(result.get('error') or 'Live encoding worker failed')
                    self._publish(packet,result,payload)
                except Exception as exc:
                    self._dispose(process); process = None
                    with self._lock:
                        self._process = None
                        if (not self._stop.is_set() and packet['source'] == self._source and
                                packet['revision'] == self._revision and any(self._demand().values())):
                            self._status,self._error = 'fault',str(exc)
                            self._pending = None
                finally:
                    with self._lock:
                        self._in_flight = False
        finally:
            self._dispose(process)
            with self._lock:
                self._process = None

    def snapshot(self):
        with self._lock:
            span = self._arrivals[-1]-self._arrivals[0] if len(self._arrivals)>1 else 0
            source = self._source
            return {'status': self._status,'error': self._error,'source': source,'revision': self._revision,
                    'worker_pid': self._process.pid if self._process is not None and self._process.poll() is None else None,
                    'subscriptions': {k:sum(v['kind']==k for v in self._tokens.values()) for k in ('mjpg','h264')},
                    'pending_frames': int(self._pending is not None),'in_flight_frames': int(self._in_flight),
                    'encoded': self._encoded,'replaced_pending': self._dropped,
                    'slow_subscribers_disconnected': self._slow_subscribers,
                    'input_skipped': self._skipped,'measured_hz': round((len(self._arrivals)-1)/span,2) if span>0 else None,
                    'latest': deepcopy(self._result),'metrics': dict(self._metrics),
                    'metric_p95_ms': {k: round(sorted(v)[int(.95*(len(v)-1))],3) for k,v in self._samples.items() if v}}

    def close(self):
        """Invalidate the old camera while HTTP subscriptions may stay open."""
        self.set_source(None)

    def stop(self, timeout=2.):
        self._stop.set(); self._wake.set()
        with self._lock:
            self._source = self._pending = self._result = self._jpeg = None
            self._snapshot_token = None
            self._notify_snapshot_waiters()
            self._tokens.clear(); self._revision += 1
            process,thread = self._process,self._thread
        self._terminate(process)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.,timeout))
        return thread is None or not thread.is_alive()
