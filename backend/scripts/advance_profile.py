"""Optional instrumentation of the isolated verifier's own gateway instances."""
from __future__ import annotations

from contextlib import ExitStack
from threading import current_thread
from time import perf_counter_ns
from unittest.mock import patch


class AdvanceProfile:
    """Correlate ASGI requests, single-flight workers and confirmed native frames."""

    def __init__(self):
        self.rows = {}
        self.active = None
        self.workers = {}

    def begin(self, body, arrived_ns):
        key = body["commandId"]
        if self.active is not None or key in self.rows:
            raise RuntimeError("Overlapping or duplicate advance in isolated trace")
        self.active = self.rows[key] = {
            "runId": body["binding"]["runId"], "received": arrived_ns,
            "decoded": perf_counter_ns(), "settings": [],
        }

    def finish(self):
        self.active["response"] = perf_counter_ns()
        self.active = None

    def install(self, stack: ExitStack, service):
        """Wrap only this temporary service. No native call is added or skipped."""
        provider, kernel = service.provider, service.kernel
        submit, execute, check = kernel._advances.submit, provider.execute, provider._owned_settings
        original = service.command

        def dispatch(job):
            row = self.active

            def timed_job():
                row["started"] = perf_counter_ns()
                row["nativeWorker"] = self._worker_id()
                job()

            row["submitted"] = perf_counter_ns()
            submit(timed_job)

        def native(**kwargs):
            if kwargs["action"] != "advance":
                return execute(**kwargs)
            row = self.active
            row["provider"] = perf_counter_ns()
            value = execute(**kwargs)
            row["returned"] = perf_counter_ns()
            row["frame"] = value["frame"]
            return value

        def settings(world):
            start = perf_counter_ns()
            actual = check(world)
            if self.active is not None:
                self.active["settings"].append(perf_counter_ns() - start)
            return actual

        async def command(body):
            if body["action"] != "advance":
                receipt = await original(body)
                if body["action"] == "initialize" and receipt["status"] == "succeeded":
                    self.watch_transport(stack, provider._sensor_algorithm)
                return receipt
            row = self.active
            row["service"] = perf_counter_ns()
            receipt = await original(body)
            row["committed"] = perf_counter_ns()
            return receipt

        stack.enter_context(patch.object(kernel._advances, "submit", dispatch))
        stack.enter_context(patch.object(provider, "execute", native))
        stack.enter_context(patch.object(provider, "_owned_settings", settings))
        stack.enter_context(patch.object(service, "command", command))

    def _worker_id(self):
        # Thread IDs may be reused after a pause, so compare thread objects.
        return self.workers.setdefault(current_thread(), len(self.workers) + 1)

    def watch_transport(self, stack: ExitStack, algorithm):
        send, post = algorithm._send, algorithm._post
        pending = {}

        def timed_send(parts, deadline, generation):
            row = self.active
            key = (id(parts), generation)
            pending[key] = row
            row["send"] = perf_counter_ns()
            try:
                return send(parts, deadline, generation)
            finally:
                row["resumed"] = perf_counter_ns()
                pending.pop(key, None)

        def timed_post(parts, deadline, sockets, generation):
            row = pending.get((id(parts), generation))
            if row is None:
                # The caller has timed out. Never charge another frame or
                # interfere with the transport's own deadline/slot cleanup.
                return post(parts, deadline, sockets, generation)
            row["posting"] = perf_counter_ns()
            row["httpWorker"] = self._worker_id()
            try:
                return post(parts, deadline, sockets, generation)
            finally:
                row["posted"] = perf_counter_ns()

        stack.enter_context(patch.object(algorithm, "_send", timed_send))
        stack.enter_context(patch.object(algorithm, "_post", timed_post))

    def confirmed(self, run_id, frames):
        seen = set()
        output = []
        for index, item in enumerate(frames):
            key = item["commandId"]
            row = self.rows.get(key)
            if (not row or key in seen or row["runId"] != run_id or row.get("frame") != item["frameId"]
                    or len(row["settings"]) != (2 if index else 1)):
                raise RuntimeError("Advance profile differs from replay or native settings checks")
            seen.add(key)
            names = ["received", "decoded", "service", "submitted", "started", "provider",
                     "returned", "committed", "response"]
            labels = ["asgiInput", "bodyValidation", "admission", "nativeDispatch", "workerGuard",
                      "provider", "receiptAndResume", "responseEncoding"]
            times = {label: row[b] - row[a] for label, a, b in zip(labels, names, names[1:])}
            times["preWriteSettings"] = row["settings"][-1]
            if index:
                times.update(inputSettings=row["settings"][0], httpDispatch=row["posting"] - row["send"],
                             httpExchange=row["posted"] - row["posting"], httpResume=row["resumed"] - row["posted"])
                if not row["provider"] <= row["send"] <= row["resumed"] <= row["returned"]:
                    raise RuntimeError("HTTP trace escaped the native step")
            if min(times.values()) < 0:
                raise RuntimeError("Invalid advance timing order")
            output.append({"frame": row["frame"], "nativeWorker": row["nativeWorker"],
                           "httpWorker": row.get("httpWorker"),
                           "stagesMs": {name: round(ns / 1e6, 5) for name, ns in times.items()}})
        if seen != {key for key, row in self.rows.items() if row["runId"] == run_id}:
            raise RuntimeError("Unmatched advance in diagnostic trace")
        return output
