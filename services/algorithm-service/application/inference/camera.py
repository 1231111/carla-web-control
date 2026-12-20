"""Bound browser-visible detections to the requested image and server model."""
from __future__ import annotations

import threading

from cluster_runtime.camera_wire import decode_request, encode_result


class CameraInference:
    def __init__(self, worker):
        self.worker = worker
        self._metadata = worker.profile.metadata(intra_op_threads=worker.threads)
        self._lock = threading.Lock()
        self._closed = False

    def ready(self, deadline):
        with self._lock:
            if self._closed:
                raise RuntimeError("Camera service stopped")
            return self.worker.ready(deadline)

    def infer(self, body, deadline):
        header, raw = decode_request(body)
        if header["model_profile"] != self._metadata:
            raise ValueError("Camera model does not match I1 configuration")
        with self._lock:
            if self._closed:
                raise RuntimeError("Camera service stopped")
            try:
                result, preview = self.worker.exchange(header, raw, deadline)
                return encode_result({**result, "model_profile": self._metadata,
                                      "request_id": header["request_id"]}, preview)
            except Exception as exc:
                # Never reuse a damaged pipe, or publish a frame after an IPC error.
                self.worker.close()
                raise RuntimeError("Camera worker unavailable") from exc

    def close(self):
        with self._lock:
            self._closed = True
            self.worker.close()
