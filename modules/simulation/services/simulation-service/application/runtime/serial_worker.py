"""One reusable daemon for callers that already enforce single-flight admission."""
from __future__ import annotations

from contextvars import Context
from threading import Condition, Lock, Thread
from time import monotonic
from weakref import WeakMethod, finalize


class _Handoff:
    def __init__(self):
        self.condition = Condition()
        self.job = None
        self.idle_alarm = None
        self.closed = False

    def submit(self, job):
        with self.condition:
            if self.closed or self.job is not None:
                raise RuntimeError("worker handoff unavailable")
            self.job = job
            self.condition.notify()

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify()

    def serve(self):
        while True:
            with self.condition:
                # Re-read the deadline after every wake, including a renewal
                # that shortens the lease. An admitted job always takes priority.
                while not self.closed and self.job is None:
                    if self.idle_alarm is None:
                        self.condition.wait()
                    else:
                        deadline, callback = self.idle_alarm
                        remaining = deadline - monotonic()
                        if remaining <= 0:
                            self.idle_alarm = None
                            break
                        self.condition.wait(remaining)
                # Close never cancels an admitted job, including the instant
                # after a previous future completed but before this next wake.
                if self.job is not None:
                    job, self.job = self.job, None
                elif self.closed:
                    return
                else:
                    # Never acquire the owner's lock under the handoff lock.
                    job = callback()
                    if job is None:
                        return
            try:
                Context().run(job)
            finally:
                # Do not retain a Run, native handles or a payload while idle.
                del job


class SerialWorker:
    """Nonblocking handoff, with no backlog of commands or automatic retries."""

    def __init__(self, name):
        self._name = name
        self._lock = Lock()
        self._thread = self._slot = self._cleanup = None

    def submit(self, job):
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                slot = _Handoff()
                worker = Thread(target=slot.serve, daemon=True, name=self._name)
                worker.start()
                self._slot, self._thread = slot, worker
                self._cleanup = finalize(self, slot.close)
            self._slot.submit(job)

    def arm_idle(self, delay, callback):
        """Wake the existing worker to recheck ownership, without retaining it."""
        with self._lock:
            if self._slot is not None:
                with self._slot.condition:
                    self._slot.idle_alarm = (monotonic() + delay, WeakMethod(callback))
                    self._slot.condition.notify()

    def close(self):
        # Never join a possibly blocked native call or resolver on a control path.
        with self._lock:
            if self._cleanup is not None:
                self._cleanup()
                self._thread = self._slot = self._cleanup = None
