"""Opt-in confirmation timings. Never add profiling fields to a Run or replay."""
from __future__ import annotations

from contextvars import ContextVar
import json
import logging
import os
from time import perf_counter_ns


_active = ContextVar("carla_checkpoint_trace", default=None)
_logger = logging.getLogger("app.checkpoint_timing")


def begin_batch():
    if os.environ.get("AW_HIL_TRACE_CHECKPOINTS") == "1":
        return _active.set(_Trace())
    return None


class _Trace:
    # The loop waits for exactly one append. asyncio.to_thread copies the
    # context, so its worker and the awaiting task share this trace in order.
    def __init__(self):
        self.rows = []
        self.stop = {}
        self.stop_last = None
        self.stage = None
        self.last = 0

    def mark(self, key):
        now = perf_counter_ns()
        self.stage[key] = self.stage.get(key, 0) + now - self.last
        self.last = now


def begin_frame(frame):
    trace = _active.get()
    if trace is not None:
        trace.stage = {}
        trace.rows.append((frame, trace.stage))
        trace.last = perf_counter_ns()


def mark(name):
    trace = _active.get()
    if trace is not None and trace.stage is not None:
        trace.mark(name)


def end_frame():
    trace = _active.get()
    if trace is not None and trace.stage is not None:
        trace.mark("complete")
        trace.stage = None


def begin_stop():
    trace = _active.get()
    if trace is not None:
        trace.stop_last = perf_counter_ns()


def mark_stop(name):
    # Ordinary frame-write marks remain disabled throughout publication.
    trace = _active.get()
    if trace is not None and trace.stop_last is not None:
        now = perf_counter_ns()
        trace.stop[name] = now - trace.stop_last
        trace.stop_last = now


def finish_batch(token, run_id):
    if token is None:
        return
    trace = _active.get()
    _active.reset(token)
    # Buffer at most one bounded loop. No logging I/O on the timed step path.
    rows = [{"frame": frame, "stagesMs": {k: round(ns / 1e6, 5) for k, ns in stages.items()}}
            for frame, stages in trace.rows]
    stop = {k: round(ns / 1e6, 5) for k, ns in trace.stop.items()}
    _logger.warning("CARLA_CHECKPOINT_TIMING %s",
                    json.dumps({"runId": run_id, "rows": rows, "stopMs": stop}, separators=(",", ":")))
