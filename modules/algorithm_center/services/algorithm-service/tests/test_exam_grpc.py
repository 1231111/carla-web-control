"""Real loopback mTLS exam unary adapter; fixed fixtures, no CARLA or hardware."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import importlib
import importlib.util
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import time
import unittest

import grpc

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT.parents[3]
SPEC = importlib.util.spec_from_file_location("_exam_grpc_algorithm_service", PROJECT / "main.py")
service = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(service)
sys.path.insert(0, str(ROOT / "deploy/cluster"))
from test_tls_helpers import TestTLS
from cluster_runtime.exam_contracts import MAX_FRAME_BYTES, bounded_json, output_header
from cluster_runtime.input_catalog import fixed_check_frame
from cluster_runtime.transport import strict_json

ExamRegistry = importlib.import_module("_aw_hil_algorithm_service.application.exam_registry").ExamRegistry
METHOD = "/aw_hil.exam.v1.Algorithm/Infer"
SELECTED = [dict(inputId=key, frequencyHz=20., required=True) for key in ("ego_state", "target_speed")]


class ExamGrpcTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.tls = TestTLS(self.temporary.name)
        self.token = secrets.token_urlsafe(32)
        self.token_file = self.tls.path / "exam.token"
        self.token_file.write_text(self.token, encoding="ascii")
        self.calls = []
        self.calls_lock = threading.Lock()
        self.timeout_cancelled = threading.Event()
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.addCleanup(self.pool.shutdown, wait=True, cancel_futures=True)
        self.server = grpc.server(self.pool, options=[
            ("grpc.max_send_message_length", MAX_FRAME_BYTES),
            ("grpc.max_receive_message_length", MAX_FRAME_BYTES)])
        handler = grpc.unary_unary_rpc_method_handler(self.infer,
            request_deserializer=strict_json, response_serializer=bounded_json)
        self.server.add_generic_rpc_handlers((grpc.method_handlers_generic_handler(
            "aw_hil.exam.v1.Algorithm", {"Infer": handler}),))
        base = self.tls.path
        credentials = grpc.ssl_server_credentials(
            [(base.joinpath("server.key").read_bytes(), base.joinpath("server.crt").read_bytes())],
            root_certificates=base.joinpath("ca.crt").read_bytes(), require_client_auth=True)
        port = self.server.add_secure_port("127.0.0.1:0", credentials)
        self.assertGreater(port, 0)
        self.target = "127.0.0.1:" + str(port)
        self.server.start()
        self.addCleanup(lambda: self.server.stop(0).wait(3))
        self.registry = ExamRegistry(Path(self.temporary.name) / "registry", slots=1)
        self.addCleanup(self.registry.close)

    def infer(self, frame, context):
        metadata = dict(context.invocation_metadata())
        if metadata.get("authorization") != "Bearer " + self.token:
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "exam service credential required")
        if metadata.get("x-aw-exam-version") != "aw-hil.exam/1":
            context.abort(grpc.StatusCode.FAILED_PRECONDITION, "aw-hil.exam/1 required")
        identity = context.auth_context().get("x509_common_name", ())
        if identity != [b"isolated-client"]:
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "client certificate required")
        with self.calls_lock:
            self.calls.append(dict(frame=deepcopy(frame), peer=context.peer(),
                clientIdentity=[value.decode("ascii") for value in identity]))
        if frame["runId"] == "deadline":
            cancelled = threading.Event()
            context.add_callback(cancelled.set)
            if cancelled.wait(2):
                self.timeout_cancelled.set()
            return output_header(frame, "control", status="rejected", reason="cancelled protocol fixture")
        reply = output_header(frame, "control", reason="real-mtls-fixed-protocol-fixture")
        reply["control"] = {"throttle": 0., "brake": 1., "steer": 0.}
        if frame["runId"] == "wrong-frame":
            reply["frameId"] += 1
        if frame["runId"] == "wrong-contract":
            reply["contractVersion"] = "control/2"
        return reply

    def registration(self):
        base = self.tls.path
        return dict(name="real-mtls-control-fixture", type="control", contractVersion="control/1",
            implementationVersion="grpc-fixture-1", outputMode="control", selectedInputs=deepcopy(SELECTED),
            timeoutMs=1000., resource=dict(cpuCores=1., memoryMb=128, gpuCount=0),
            transport=dict(kind="grpc", target=self.target, caFile=str(base / "ca.crt"),
                certFile=str(base / "client.crt"), keyFile=str(base / "client.key"), tokenFile=str(self.token_file)))

    def ready(self):
        record = self.registry.register(self.registration())
        checked = self.registry.check(record["id"])
        self.assertEqual(checked["state"], "ready", checked)
        self.assertTrue(checked["check"]["fixtureOnly"])
        self.assertTrue(checked["check"]["restartRecoveryChecked"])
        self.assertTrue(checked["check"]["resourceReleaseConfirmed"])
        self.assertFalse(checked["productionAccepted"])
        return record["id"]

    def frame(self, run, deadline=1000.):
        frame = fixed_check_frame("control", SELECTED)
        frame.update(runId=run, deadlineMs=deadline)
        return frame

    def test_mtls_registry_check_restart_lease_exchange_and_owned_channel_close(self):
        identity = self.ready()
        self.assertEqual([call["frame"]["frameId"] for call in self.calls], [1, 2, 3])
        self.assertTrue(all(call["clientIdentity"] == ["isolated-client"] for call in self.calls))
        lease = self.registry.lease(dict(algorithmId=identity, runId="formal"))
        adapter = self.registry.leases[lease["leaseId"]]["workers"][0]["adapter"]
        result = self.registry.execute(lease["leaseId"], self.frame("formal"))
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(result["output"]["frameId"], 1)
        self.assertEqual(result["receipts"][0]["implementationVersion"], "grpc-fixture-1")
        self.assertEqual(set(self.calls[-1]["frame"]["inputs"]), {"ego_state", "target_speed"})
        self.assertTrue(self.registry.release(lease["leaseId"])["released"])
        self.assertIsNone(adapter.channel)
        self.assertTrue(self.registry.release(lease["leaseId"])["replayed"])
        self.assertEqual(self.registry.get(identity)["state"], "released")

    def test_remote_wrong_contract_frame_and_deadline_reject_and_release(self):
        for run, expected in (("wrong-contract", "contract_version"),
                              ("wrong-frame", "frame_mismatch"),
                              ("deadline", "grpc_deadline_exceeded")):
            with self.subTest(run=run):
                identity = self.ready()
                lease = self.registry.lease(dict(algorithmId=identity, runId=run))
                adapter = self.registry.leases[lease["leaseId"]]["workers"][0]["adapter"]
                start = time.monotonic()
                result = self.registry.execute(lease["leaseId"], self.frame(run, 50. if run == "deadline" else 1000.))
                elapsed = time.monotonic() - start
                self.assertEqual(result["status"], "rejected", result)
                self.assertEqual(result["reason"], expected, result)
                self.assertTrue(result["released"])
                self.assertIsNone(result["output"])
                self.assertEqual(result["safety"]["control"]["brake"], 1.)
                self.assertIsNone(adapter.channel)
                if run == "deadline":
                    self.assertLess(elapsed, 1.)
                    self.assertTrue(self.timeout_cancelled.wait(1), "server must observe client deadline cancellation")

    def test_real_mtls_requires_client_identity_bearer_and_exam_version(self):
        base = self.tls.path
        configurations = (
            (grpc.ssl_channel_credentials(base.joinpath("ca.crt").read_bytes()), self.token, "aw-hil.exam/1", grpc.StatusCode.UNAVAILABLE),
            (grpc.ssl_channel_credentials(base.joinpath("ca.crt").read_bytes(), base.joinpath("client.key").read_bytes(), base.joinpath("client.crt").read_bytes()), "wrong" * 8, "aw-hil.exam/1", grpc.StatusCode.UNAUTHENTICATED),
            (grpc.ssl_channel_credentials(base.joinpath("ca.crt").read_bytes(), base.joinpath("client.key").read_bytes(), base.joinpath("client.crt").read_bytes()), self.token, "aw-hil.exam/2", grpc.StatusCode.FAILED_PRECONDITION),
        )
        for credentials, token, version, expected in configurations:
            with self.subTest(expected=expected), grpc.secure_channel(self.target, credentials) as channel:
                infer = channel.unary_unary(METHOD, request_serializer=bounded_json, response_deserializer=strict_json)
                with self.assertRaises(grpc.RpcError) as caught:
                    infer(self.frame("unauthorized"), timeout=1., metadata=(
                        ("authorization", "Bearer " + token), ("x-aw-exam-version", version)))
                self.assertEqual(caught.exception.code(), expected)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
