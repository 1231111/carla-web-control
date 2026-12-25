"""Bounded JSON preparation and one socket writer per realtime connection.

Only immutable prepared text is fanned out to clients. Snapshot readers and
JSON encoding run on shared fixed worker lanes, never per-client producers.
"""
from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from concurrent.futures import Future
from dataclasses import dataclass
import json
import queue
import threading
import time


class DeliveryClosed(RuntimeError):
    pass


# Replaceable topics keep only the newest prepared message per kind. The Actor
# lane is replaceable for the same reason as the vehicle lane: a consumer that
# falls behind must not be fed a backlog of stale actor boxes.
_REPLACEABLE_KINDS = frozenset({"state", "sensor_telemetry", "actors"})


class DeliveryMetrics:
    def __init__(self):
        self._lock = threading.Lock()
        self._counts = defaultdict(int)
        self._samples = defaultdict(lambda: deque(maxlen=256))
        self._clients = {}

    def count(self, name, value=1):
        with self._lock:
            self._counts[name] += value

    def observe(self, name, milliseconds):
        with self._lock:
            self._samples[name].append(max(0.0, float(milliseconds)))

    def client(self, identity, **values):
        with self._lock:
            if values:
                self._clients[identity] = values
            else:
                self._clients.pop(identity, None)

    def snapshot(self):
        with self._lock:
            counts = dict(self._counts)
            samples = {name: tuple(values) for name, values in self._samples.items()}
            clients = tuple(self._clients.values())
        timings = {}
        for name, values in samples.items():
            ordered = sorted(values)
            timings[name] = {"samples": len(ordered), "p50_ms": round(ordered[(len(ordered) - 1) // 2], 3),
                "p95_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * .95))], 3),
                "max_ms": round(ordered[-1], 3)} if ordered else {"samples": 0}
        return {"counters": counts, "timings": timings,
            "connections": {"active": len(clients),
                "reliable_pending": sum(item.get("reliable", 0) for item in clients),
                "latest_pending": sum(item.get("latest", 0) for item in clients),
                "sending": sum(bool(item.get("sending")) for item in clients)},
            "sample_window": 256}


class BoundedEncoder:
    """One daemon worker and a bounded FIFO, including cancellation cleanup."""
    def __init__(self, metrics, capacity=32):
        self.metrics = metrics
        self.capacity = capacity
        self._queue = queue.Queue(maxsize=capacity)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = None

    def submit(self, callback):
        with self._lock:
            if self._stop.is_set():
                raise DeliveryClosed("Realtime encoder is stopped")
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="ws-reliable-encoder", daemon=True)
                self._thread.start()
            future = Future()
            try:
                self._queue.put_nowait((future, callback, time.perf_counter()))
            except queue.Full:
                self.metrics.count("encoder_rejected")
                raise DeliveryClosed("Realtime encoder capacity exceeded") from None
            return future

    def _run(self):
        while not self._stop.is_set():
            try:
                future, callback, queued = self._queue.get(timeout=.05)
            except queue.Empty:
                continue
            try:
                if not future.set_running_or_notify_cancel():
                    continue
                self.metrics.observe("encode_queue", (time.perf_counter() - queued) * 1000)
                if self._stop.is_set():
                    raise DeliveryClosed("Realtime encoder stopped before work began")
                future.set_result(callback())
            except BaseException as exc:
                if not future.done():
                    future.set_exception(exc)
            finally:
                self._queue.task_done()

    def close(self, join_timeout=.1):
        with self._lock:
            self._stop.set()
            while True:
                try:
                    future, _callback, _queued = self._queue.get_nowait()
                except queue.Empty:
                    break
                future.cancel()
                self._queue.task_done()
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(max(0, join_timeout))
        return thread is None or not thread.is_alive()


@dataclass(frozen=True)
class PreparedMessage:
    kind: str
    text: str
    prepared_at: float
    byte_count: int


def prepare_message(payload, metrics, *, prepared_at=None):
    started = time.perf_counter()
    text = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    kind = payload.get("type", "unknown")
    metrics.observe("serialize_" + kind, (time.perf_counter() - started) * 1000)
    metrics.count("serialized_" + kind)
    return PreparedMessage(kind, text, started if prepared_at is None else prepared_at, len(text.encode("utf-8")))


async def send_prepared(websocket, message):
    # Keep original sensor/cache timestamps immutable. The small top-level
    # delivery field accounts for known server read/encode/queue time without
    # parsing or recursively serializing the large shared payload per client.
    age_ms = round(max(0., time.perf_counter() - message.prepared_at) * 1000, 3)
    text = message.text[:-1] + ',"delivery_age_ms":' + str(age_ms) + '}'
    if hasattr(websocket, "send_text"):
        await websocket.send_text(text)
    else:
        # Compatibility for small historical transport fakes. Real Starlette
        # sockets always take the already serialized send_text path.
        await websocket.send_json(json.loads(text))


class LatestMessageWriter:
    """Reliable FIFO has priority; state-like topics each own one latest slot."""
    def __init__(self, websocket, metrics, *, send_timeout=2.0, reliable_capacity=16):
        self.websocket, self.metrics = websocket, metrics
        self.send_timeout = max(.01, float(send_timeout))
        self.reliable_capacity = max(1, int(reliable_capacity))
        self._reliable = deque()
        self._latest = {}
        self._wake = asyncio.Event()
        self._closed = False
        self._reason = None
        self._sending = False
        self._identity = id(self)
        self._sync_metrics()

    @property
    def closed(self):
        return self._closed

    def _sync_metrics(self):
        self.metrics.client(self._identity, reliable=len(self._reliable), latest=len(self._latest), sending=self._sending)

    def offer_latest(self, message):
        if self._closed:
            return False
        if message.kind not in _REPLACEABLE_KINDS:
            raise ValueError("Only replaceable realtime topics may be coalesced")
        if message.kind in self._latest:
            self.metrics.count("coalesced_" + message.kind)
        self._latest[message.kind] = (message, time.perf_counter())
        self._sync_metrics()
        self._wake.set()
        return True

    async def send_reliable(self, message):
        if self._closed:
            raise DeliveryClosed(self._reason or "Realtime socket is closed")
        if len(self._reliable) >= self.reliable_capacity:
            self.metrics.count("reliable_overflow")
            self.close("Reliable realtime queue capacity exceeded")
            raise DeliveryClosed(self._reason)
        completion = asyncio.get_running_loop().create_future()
        self._reliable.append((message, time.perf_counter(), completion))
        self._sync_metrics()
        self._wake.set()
        try:
            await completion
        finally:
            # Cancellation does not grow a queue of messages nobody is waiting
            # for. An already selected send still remains single-flight.
            if completion.cancelled():
                self._reliable = deque(item for item in self._reliable if item[2] is not completion)
                self._sync_metrics()

    def close(self, reason="Realtime connection closed"):
        if self._closed:
            return
        self._closed, self._reason = True, str(reason)
        for _message, _queued, completion in self._reliable:
            if not completion.done():
                completion.set_exception(DeliveryClosed(self._reason))
        self._reliable.clear()
        self._latest.clear()
        self._wake.set()
        self._sync_metrics()

    async def run(self):
        current_completion = None
        try:
            while not self._closed:
                if not self._reliable and not self._latest:
                    self._wake.clear()
                    await self._wake.wait()
                    continue
                if self._reliable:
                    message, queued, current_completion = self._reliable.popleft()
                else:
                    # Oldest pending type goes first, so continuous telemetry
                    # cannot indefinitely starve a pending world update.
                    kind = min(self._latest, key=lambda key: self._latest[key][1])
                    message, queued = self._latest.pop(kind)
                    current_completion = None
                self.metrics.observe("queue_" + message.kind, (time.perf_counter() - queued) * 1000)
                self.metrics.observe("prepared_age_" + message.kind, (time.perf_counter() - message.prepared_at) * 1000)
                self._sending = True
                self._sync_metrics()
                started = time.perf_counter()
                try:
                    await asyncio.wait_for(send_prepared(self.websocket, message), self.send_timeout)
                except asyncio.TimeoutError:
                    self.metrics.count("send_timeouts")
                    raise DeliveryClosed("Slow realtime client exceeded send deadline") from None
                finally:
                    self.metrics.observe("send_" + message.kind, (time.perf_counter() - started) * 1000)
                    self._sending = False
                    self._sync_metrics()
                self.metrics.count("sent_" + message.kind)
                self.metrics.count("sent_bytes", message.byte_count)
                if current_completion is not None and not current_completion.done():
                    current_completion.set_result(None)
                current_completion = None
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.metrics.count("writer_failures")
            self.close(str(exc))
        finally:
            if current_completion is not None and not current_completion.done():
                current_completion.set_exception(DeliveryClosed(self._reason or "Realtime writer stopped"))
            self.close(self._reason or "Realtime writer stopped")
            self.metrics.client(self._identity)
            if self._reason and hasattr(self.websocket, "close"):
                try:
                    await asyncio.wait_for(self.websocket.close(code=1013, reason=self._reason[:100]), .2)
                except (Exception, asyncio.CancelledError):
                    pass


_VOLATILE = {"time", "observed_at", "age_ms", "input_age_ms", "rpc_age_ms", "frame_age_ms",
             "observation_age_ms", "collection_ms"}


def content_fingerprint(value, path=()):
    """Exclude clock-only fields, retain source/measurement/status/config data."""
    if isinstance(value, dict):
        return tuple((key, content_fingerprint(item, path + (key,))) for key, item in sorted(value.items())
            if key not in _VOLATILE and not (key == "received_at" and path == ("sensor_telemetry",)))
    if isinstance(value, (tuple, list)):
        return tuple(content_fingerprint(item, path) for item in value)
    return value


class SharedTopicPump:
    """One fixed producer lane per topic, regardless of subscriber count."""
    def __init__(self, kind, reader, publish, active, metrics, *, interval, heartbeat, revision=None):
        self.kind, self.reader, self.publish, self.active, self.metrics = kind, reader, publish, active, metrics
        self.interval, self.heartbeat, self.revision = interval, heartbeat, revision
        self.latest = None
        self._key = self._revision = None
        self._stop, self._wake = threading.Event(), threading.Event()
        self._force = threading.Event()
        self._thread = None

    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="ws-publish-" + self.kind, daemon=True)
        self._thread.start()

    def wake(self, force=False):
        if force:
            self._force.set()
        self._wake.set()

    def _run(self):
        last_started = None
        while not self._stop.is_set():
            if not self.active():
                self._wake.wait(.1); self._wake.clear()
                continue
            if last_started is not None:
                # Subscription/notification wakeups may request fresh data,
                # but never turn many clients into an unthrottled read loop.
                interval = min(self.interval, .25) if self._force.is_set() else self.interval
                remaining = last_started + interval - time.perf_counter()
                if remaining > 0:
                    self._wake.wait(remaining); self._wake.clear()
                    continue
            started = time.perf_counter()
            last_started = started
            force = self._force.is_set()
            self._force.clear()
            try:
                revision = self.revision() if self.revision is not None else None
                due = self.latest is None or started - self.latest.prepared_at >= self.heartbeat
                if self.revision is not None and revision == self._revision and not due and not force:
                    self.metrics.count("unchanged_" + self.kind)
                else:
                    read_started = time.perf_counter()
                    value = self.reader()
                    self.metrics.observe("snapshot_" + self.kind, (time.perf_counter() - read_started) * 1000)
                    if not isinstance(value, dict):
                        raise TypeError("Realtime topic reader must return a dictionary")
                    key = revision if self.revision is not None else content_fingerprint(value)
                    if key != self._key or due or force:
                        payload = {"type": self.kind, "time": time.time()}
                        if self.kind == "state":
                            payload["status"] = value
                        else:
                            payload.update(value)
                        message = prepare_message(payload, self.metrics, prepared_at=read_started)
                        self._key, self._revision = key, revision
                        if not self._stop.is_set():
                            self.latest = message
                            self.publish(message)
                    else:
                        self.metrics.count("unchanged_" + self.kind)
            except Exception:
                self.metrics.count("publisher_errors_" + self.kind)
            elapsed = time.perf_counter() - started
            self.metrics.observe("publisher_" + self.kind, elapsed * 1000)
            self._wake.wait(max(.01, self.interval - elapsed))
            self._wake.clear()

    def close(self, join_timeout=.1):
        self._stop.set(); self._wake.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(max(0, join_timeout))
        return self._thread is None or not self._thread.is_alive()


class RealtimeDeliveryHub:
    def __init__(self, status_reader, telemetry_reader, *, actors_reader=None,
                 revision=None, send_timeout=2., reliable_capacity=16):
        self.metrics = DeliveryMetrics()
        self.encoder = BoundedEncoder(self.metrics)
        self.send_timeout, self.reliable_capacity = send_timeout, reliable_capacity
        self._lock = threading.Lock()
        self._subscribers = {}
        self._loop_pending = {}
        self._scheduled = set()
        self._lag_tasks = {}
        self._closed = False
        self.world = SharedTopicPump("state", status_reader, self._publish, self.active, self.metrics,
            interval=2., heartbeat=10., revision=revision)
        self.telemetry = SharedTopicPump("sensor_telemetry", telemetry_reader, self._publish, self.active, self.metrics,
            interval=.25, heartbeat=2.) if telemetry_reader is not None else None
        # Surrounding Actor boxes used to travel inside the two-second world
        # snapshot, so a moving lead vehicle jumped a full two seconds at a
        # time. This lane reads one cached frame per tick and only the Actor
        # list: ten updates per second, replacing the previous sample instead
        # of queueing it. The heartbeat keeps a stationary world refreshing so
        # consumers can tell a slow scene from a stopped lane.
        self.actors = SharedTopicPump("actors", actors_reader, self._publish, self.active, self.metrics,
            interval=.1, heartbeat=.5) if actors_reader is not None else None

    @property
    def closed(self):
        return self._closed

    def active(self):
        with self._lock:
            return bool(self._subscribers) and not self._closed

    def _publish(self, message):
        # Cross-thread notifications are latest slots too. A stalled event loop
        # must not accumulate one call_soon callback per sample/client.
        with self._lock:
            loops = tuple(set(self._subscribers.values()))
            schedule = []
            for loop in loops:
                if loop.is_closed():
                    continue
                pending = self._loop_pending.setdefault(loop, {})
                if message.kind in pending:
                    self.metrics.count("fanout_coalesced_" + message.kind)
                pending[message.kind] = message
                if loop not in self._scheduled:
                    self._scheduled.add(loop)
                    schedule.append(loop)
        for loop in schedule:
            try:
                loop.call_soon_threadsafe(self._drain, loop)
            except RuntimeError:
                with self._lock:
                    self._scheduled.discard(loop)
                    self._loop_pending.pop(loop, None)

    def _drain(self, loop):
        with self._lock:
            pending = self._loop_pending.pop(loop, {})
            self._scheduled.discard(loop)
            writers = tuple(writer for writer, owner in self._subscribers.items() if owner is loop)
        for writer in writers:
            for message in pending.values():
                writer.offer_latest(message)

    async def prepare(self, payload):
        future = self.encoder.submit(lambda: prepare_message(payload, self.metrics))
        return await asyncio.wrap_future(future)

    def subscribe(self, writer):
        loop = asyncio.get_running_loop()
        with self._lock:
            if self._closed:
                raise DeliveryClosed("Realtime publisher is closed")
            self._subscribers[writer] = loop
            if loop not in self._lag_tasks:
                self._lag_tasks[loop] = loop.create_task(self._measure_loop_lag())
        self.world.start()
        self.world.wake(force=self.world.latest is None or time.perf_counter() - self.world.latest.prepared_at > .25)
        if self.telemetry is not None:
            self.telemetry.start()
            self.telemetry.wake(force=self.telemetry.latest is None or time.perf_counter() - self.telemetry.latest.prepared_at > .25)
        if self.actors is not None:
            self.actors.start()
            self.actors.wake(force=self.actors.latest is None or time.perf_counter() - self.actors.latest.prepared_at > .1)

    def unsubscribe(self, writer):
        with self._lock:
            loop = self._subscribers.pop(writer, None)
            idle = loop is not None and loop not in self._subscribers.values()
            task = self._lag_tasks.pop(loop, None) if idle else None
            if idle:
                self._loop_pending.pop(loop, None)
                self._scheduled.discard(loop)
        if task is not None:
            task.cancel()

    async def hello(self):
        # First image/state preparation is shared; all simultaneous new sockets
        # wait on the same producer rather than reading the large cache again.
        started = time.perf_counter()
        while ((self.world.latest is None or time.perf_counter() - self.world.latest.prepared_at > .25)
                and time.perf_counter() - started < 1.):
            await asyncio.sleep(.005)
        message = self.world.latest
        if message is None or time.perf_counter() - message.prepared_at > 1.:
            return await self.prepare({"type": "hello", "time": time.time(),
                "status": {"connected": None, "status_freshness": {"state": "waiting", "age_ms": None}}})
        def retag():
            text = message.text.replace('"type":"state"', '"type":"hello"', 1)
            return PreparedMessage("hello", text, message.prepared_at, len(text.encode("utf-8")))
        return await asyncio.wrap_future(self.encoder.submit(retag))

    async def _measure_loop_lag(self):
        while True:
            due = time.perf_counter() + .05
            await asyncio.sleep(.05)
            self.metrics.observe("event_loop_lag", max(0, time.perf_counter() - due) * 1000)

    def close(self, join_timeout=.1):
        with self._lock:
            self._closed = True
            targets, tasks = tuple(self._subscribers.items()), tuple(self._lag_tasks.items())
            self._subscribers.clear(); self._lag_tasks.clear()
            self._loop_pending.clear(); self._scheduled.clear()
        for writer, loop in targets:
            if not loop.is_closed():
                loop.call_soon_threadsafe(writer.close, "Realtime service stopping")
        for loop, task in tasks:
            if not loop.is_closed():
                loop.call_soon_threadsafe(task.cancel)
        stopped = self.world.close(join_timeout)
        if self.telemetry is not None:
            stopped = self.telemetry.close(join_timeout) and stopped
        if self.actors is not None:
            stopped = self.actors.close(join_timeout) and stopped
        return self.encoder.close(join_timeout) and stopped
