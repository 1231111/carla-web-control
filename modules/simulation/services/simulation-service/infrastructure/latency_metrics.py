"""Small in-memory timings; no frame payloads or unbounded diagnostic history."""
from collections import deque
import math
import threading


class LatencyMetrics:
    def __init__(self, capacity=256):
        self.capacity = capacity
        self._lock = threading.Lock()
        self._stages = {}

    def observe(self, stage, elapsed_seconds):
        if not math.isfinite(elapsed_seconds) or elapsed_seconds < 0:
            return
        with self._lock:
            item = self._stages.setdefault(stage, {'count': 0, 'samples': deque(maxlen=self.capacity)})
            item['count'] += 1
            item['samples'].append(elapsed_seconds * 1000)

    def snapshot(self):
        with self._lock:
            stages = {key: (item['count'], list(item['samples'])) for key, item in self._stages.items()}
        result = {}
        for stage, (count, samples) in stages.items():
            samples.sort()
            pick = lambda percentile: round(samples[min(len(samples) - 1, math.ceil(percentile * len(samples)) - 1)], 3)
            result[stage] = {'count': count, 'window_samples': len(samples), 'p50_ms': pick(.5),
                             'p95_ms': pick(.95), 'max_ms': round(samples[-1], 3)}
        return result
