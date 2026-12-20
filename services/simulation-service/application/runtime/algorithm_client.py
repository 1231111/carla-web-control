"""I1 transport for the existing, explicitly bound REST braking plugin."""
import time

from cluster_runtime.transport import Endpoint

from .brake_service_client import BrakePluginInvalid, BrakePluginTimeout, RemoteBrakePlugin
from .braking_contract import CLUSTER_BRAKING_PATH, MAX_REPLY_BYTES
from .serial_worker import SerialWorker


class ClusterBrakePlugin(RemoteBrakePlugin):
    """Keep the original single-flight admission, deadline and reply validation."""

    def __init__(self, endpoint, allowed_origins):
        super().__init__(endpoint, allowed_origins)
        self._endpoint = Endpoint.from_env("AW_HIL_ALGORITHM")
        if endpoint != self._endpoint.origin + CLUSTER_BRAKING_PATH:
            raise BrakePluginInvalid("制动插件的冻结地址与 I1 算法服务配置不一致")
        self._worker = SerialWorker("i1-brake-inference")
        self._verified = False

    def _submit(self, send):
        worker = self._worker
        if worker is None:
            raise BrakePluginInvalid("I1 制动插件已关闭")
        worker.submit(send)

    @staticmethod
    def _remaining(deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise BrakePluginTimeout("制动算法已超过本帧截止时间")
        return remaining

    def _post(self, body, deadline):
        if not self._verified:
            # Check the role before disclosing a Run. The first call still shares
            # the frame's absolute deadline with connection setup and inference.
            self._endpoint.verify("algorithm-runtime", timeout=self._remaining(deadline))
            self._verified = True
        else:
            self._endpoint.ensure_role("algorithm-runtime", timeout=self._remaining(deadline))
        return self._endpoint.json("POST", CLUSTER_BRAKING_PATH, body,
                                   timeout=self._remaining(deadline), max_bytes=MAX_REPLY_BYTES)

    def close(self):
        worker, self._worker = self._worker, None
        if worker is not None:
            # The keep-alive connection belongs to this worker thread.
            try:
                worker.submit(self._endpoint.close)
            except RuntimeError:
                # A timed-out job may still occupy the handoff. Closing the
                # worker drains that job and releases its thread-local socket.
                pass
            finally:
                worker.close()
