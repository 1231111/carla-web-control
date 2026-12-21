"""mTLS gRPC per-frame channel between simulation (S1) and algorithm (I1).

Commands stay on bounded HTTPS, bulk sensor data on the storage path; this
long-lived bidirectional stream carries only bounded frame state and the
control reply for the same frame. Every stream is authenticated by mutual
TLS plus the existing service token, carries the cluster contract version,
and enforces strictly increasing frame numbers: a replayed or reordered
frame aborts the stream instead of being applied twice.
"""
from __future__ import annotations

from concurrent import futures
import hmac
import math
import os
from pathlib import Path

import grpc

from . import frame_channel_pb2 as pb2
from . import frame_channel_pb2_grpc as pb2_grpc
from .transport import VERSION, token_from_env

FRAME_CONTRACT = "aw-hil.frame/1"
MAX_MESSAGE_BYTES = 256 * 1024
MAX_SENSOR_SUMMARY_BYTES = 64 * 1024
_VERSION_KEY = "x-aw-cluster-version"


def _finite(value, low, high):
    return isinstance(value, (int, float)) and math.isfinite(value) and low <= value <= high


def validate_frame(request):
    """Reject malformed frames before any algorithm sees them."""
    if request.contract_version != FRAME_CONTRACT:
        raise ValueError("frame contract version mismatch")
    if not request.run_id or len(request.run_id) > 200 or not request.vehicle_key \
            or len(request.vehicle_key) > 64:
        raise ValueError("frame run/vehicle identity missing")
    if not _finite(request.simulation_time_sec, 0, 1e9):
        raise ValueError("frame simulation time invalid")
    vehicle = request.vehicle
    if not (_finite(vehicle.speed_mps, 0, 150)
            and all(_finite(v, -1e7, 1e7) for v in
                    (vehicle.position_x_m, vehicle.position_y_m, vehicle.position_z_m))
            and _finite(vehicle.heading_deg, -360, 360)):
        raise ValueError("frame vehicle state invalid")
    control = request.candidate_control
    if not (_finite(control.throttle, 0, 1) and _finite(control.brake, 0, 1)
            and _finite(control.steer, -1, 1)):
        raise ValueError("frame candidate control out of bounds")
    if request.HasField("obstacle_distance_m") \
            and not _finite(request.obstacle_distance_m, 0, 1e6):
        raise ValueError("frame obstacle distance invalid")
    if len(request.sensor_summary) > MAX_SENSOR_SUMMARY_BYTES:
        raise ValueError("frame sensor summary exceeds bound")
    return request


def validate_reply(reply, frame):
    if reply.frame != frame:
        raise ValueError("control reply frame mismatch")
    control = reply.control
    if not (_finite(control.throttle, 0, 1) and _finite(control.brake, 0, 1)
            and _finite(control.steer, -1, 1)):
        raise ValueError("control reply out of bounds")
    return reply


class FrameChannelServicer(pb2_grpc.FrameChannelServicer):
    """handler(FrameRequest) -> ControlReply, called once per frame in order."""

    def __init__(self, handler, token):
        if not token:
            raise ValueError("frame channel token required")
        self._handler, self._token = handler, token

    def Exchange(self, request_iterator, context):
        metadata = dict(context.invocation_metadata())
        if metadata.get(_VERSION_KEY) != VERSION or not hmac.compare_digest(
                metadata.get("authorization", ""), "Bearer " + self._token):
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "frame channel authentication failed")
        last_frame = None
        for request in request_iterator:
            try:
                validate_frame(request)
            except ValueError as exc:
                context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
            if last_frame is not None and request.frame <= last_frame:
                context.abort(grpc.StatusCode.INVALID_ARGUMENT, "frame sequence must increase")
            last_frame = request.frame
            reply = self._handler(request)
            try:
                validate_reply(reply, request.frame)
            except ValueError as exc:
                context.abort(grpc.StatusCode.INTERNAL, str(exc))
            yield reply


def _read(path):
    return Path(path).read_bytes()


def server_credentials(ca_file, cert_file, key_file):
    return grpc.ssl_server_credentials(
        [(_read(key_file), _read(cert_file))],
        root_certificates=_read(ca_file), require_client_auth=True)


def channel_credentials(ca_file, cert_file, key_file):
    return grpc.ssl_channel_credentials(
        root_certificates=_read(ca_file),
        private_key=_read(key_file), certificate_chain=_read(cert_file))


_OPTIONS = [("grpc.max_send_message_length", MAX_MESSAGE_BYTES),
            ("grpc.max_receive_message_length", MAX_MESSAGE_BYTES),
            ("grpc.keepalive_time_ms", 10000),
            ("grpc.keepalive_timeout_ms", 5000),
            ("grpc.http2.max_pings_without_data", 0),
            ("grpc.enable_http_proxy", 0)]  # internal mTLS endpoints never via proxy


def make_server(handler, token, credentials, bind, *, max_workers=4):
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=max_workers), options=_OPTIONS)
    pb2_grpc.add_FrameChannelServicer_to_server(FrameChannelServicer(handler, token), server)
    port = server.add_secure_port(bind, credentials)
    if not port:
        raise ValueError(f"frame channel cannot bind {bind}")
    server.bound_port = port
    return server


class FrameClient:
    """Simulation-side stream: send one frame, read its control reply."""

    def __init__(self, target, credentials, token, *, server_name=None):
        options = list(_OPTIONS)
        if server_name:
            options.append(("grpc.ssl_target_name_override", server_name))
        self._channel = grpc.secure_channel(target, credentials, options=options)
        self._stub = pb2_grpc.FrameChannelStub(self._channel)
        self._metadata = ((_VERSION_KEY, VERSION), ("authorization", "Bearer " + token))

    def exchange(self, requests, *, timeout=None):
        """Yield validated replies for an iterable of FrameRequest, in order."""
        replies = self._stub.Exchange(iter(requests), metadata=self._metadata, timeout=timeout)
        for reply in replies:
            yield reply

    def close(self):
        self._channel.close()



def algorithm_handler(algorithm_version="frame-brake/1"):
    """Default I1 handler: mandatory/obstacle brake, else candidate control.

    This is the channel's safe baseline, not a driving algorithm: a bound
    algorithm replaces it through the same handler signature.
    """
    def handle(request):
        candidate = request.candidate_control
        if request.mandatory_brake:
            control, reason = pb2.Control(throttle=0, brake=1, steer=candidate.steer), "mandatory-safety"
        elif request.HasField("obstacle_distance_m") and request.obstacle_distance_m < 6.0 \
                and request.vehicle.speed_mps > 0:
            control, reason = pb2.Control(throttle=0, brake=1, steer=candidate.steer), "obstacle-stop"
        else:
            control, reason = candidate, "candidate-passthrough"
        return pb2.ControlReply(frame=request.frame, control=control, reason=reason,
                                algorithm_version=algorithm_version)
    return handle


def start_algorithm_server_from_env():
    """Start the I1 frame server when AW_HIL_GRPC_BIND_PORT is configured."""
    port = os.environ.get("AW_HIL_GRPC_BIND_PORT")
    if not port:
        return None
    host = os.environ.get("AW_HIL_GRPC_BIND_HOST", os.environ.get("AW_HIL_BIND_HOST", "127.0.0.1"))
    credentials = server_credentials(
        os.environ["AW_HIL_TLS_CA_FILE"], os.environ["AW_HIL_TLS_CERT_FILE"],
        os.environ["AW_HIL_TLS_KEY_FILE"])
    server = make_server(algorithm_handler(), token_from_env("AW_HIL_ALGORITHM_TOKEN_FILE"),
                         credentials, f"{host}:{port}")
    server.start()
    return server


def simulation_client_from_env():
    """Build the S1 frame client from AW_HIL_ALGORITHM_GRPC_* settings."""
    target = os.environ["AW_HIL_ALGORITHM_GRPC_TARGET"]
    credentials = channel_credentials(
        os.environ["AW_HIL_ALGORITHM_CA_FILE"], os.environ["AW_HIL_ALGORITHM_CERT_FILE"],
        os.environ["AW_HIL_ALGORITHM_KEY_FILE"])
    return FrameClient(target, credentials, token_from_env("AW_HIL_ALGORITHM_TOKEN_FILE"),
                       server_name=os.environ.get("AW_HIL_ALGORITHM_GRPC_SERVER_NAME") or None)
