"""Offline loopback: mTLS gRPC frame stream, auth and sequence gates."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))

try:
    import grpc
    from cluster_runtime import frame_channel_pb2 as pb2
    from cluster_runtime.grpc_frame import (
        FRAME_CONTRACT, FrameClient, algorithm_handler, channel_credentials,
        make_server, server_credentials)
    from test_tls_helpers import TestTLS
except ImportError:
    grpc = None

TOKEN = "t" * 40


def frame(number, **kw):
    extra = {"obstacle_distance_m": kw["obstacle"]} if "obstacle" in kw else {}
    return pb2.FrameRequest(
        contract_version=FRAME_CONTRACT, run_id="run-1", vehicle_key="ego",
        frame=number, simulation_time_sec=number * 0.05,
        vehicle=pb2.VehicleState(speed_mps=kw.get("speed", 10.0)),
        candidate_control=pb2.Control(throttle=0.5, brake=0.0, steer=0.1),
        mandatory_brake=kw.get("mandatory", False), **extra)


@unittest.skipUnless(grpc, "grpcio not installed")
class GrpcFrameLoopbackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tls = TestTLS(self.tmp.name)
        base = self.tls.path
        creds = server_credentials(base / "ca.crt", base / "server.crt", base / "server.key")
        # Unix socket: this VM intercepts TCP loopback; production uses host:port.
        self.socket = str(Path(self.tmp.name) / "frame.sock")
        self.server = make_server(algorithm_handler(), TOKEN, creds, f"unix://{self.socket}")
        self.server.start()
        self.addCleanup(self.server.stop, 0)
        self.addCleanup(self.tmp.cleanup)

    def client(self, token=TOKEN):
        base = self.tls.path
        creds = channel_credentials(base / "ca.crt", base / "client.crt", base / "client.key")
        client = FrameClient(f"unix://{self.socket}", creds, token, server_name="127.0.0.1")
        self.addCleanup(client.close)
        return client

    def test_bidirectional_stream_replies_in_frame_order(self):
        replies = list(self.client().exchange(
            [frame(1), frame(2, obstacle=3.0), frame(3, mandatory=True)], timeout=10))
        self.assertEqual([r.frame for r in replies], [1, 2, 3])
        self.assertEqual(replies[0].control.throttle, 0.5)
        self.assertEqual((replies[1].control.brake, replies[1].reason), (1.0, "obstacle-stop"))
        self.assertEqual((replies[2].control.brake, replies[2].reason), (1.0, "mandatory-safety"))

    def test_wrong_token_rejected(self):
        with self.assertRaises(grpc.RpcError) as caught:
            list(self.client(token="x" * 40).exchange([frame(1)], timeout=10))
        self.assertEqual(caught.exception.code(), grpc.StatusCode.UNAUTHENTICATED)

    def test_frame_sequence_regression_aborts(self):
        with self.assertRaises(grpc.RpcError) as caught:
            list(self.client().exchange([frame(2), frame(2)], timeout=10))
        self.assertEqual(caught.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)


if __name__ == "__main__":
    unittest.main()
