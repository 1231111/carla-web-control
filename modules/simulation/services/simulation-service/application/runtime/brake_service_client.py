"""Bounded JSON request to a configured brake-only inference service."""
from __future__ import annotations

import http.client
import json
import os
import threading
import time
from urllib.parse import urlsplit

from .braking_contract import (CONTRACT_VERSION, MAX_REPLY_BYTES, MAX_REQUEST_BYTES,
                               validate_braking_input, validate_braking_output)


class BrakePluginTimeout(TimeoutError):
    pass


class BrakePluginInvalid(ValueError):
    pass


def _url(value):
    if not isinstance(value, str) or not 0 < len(value) <= 2048 or any(ord(c) <= 32 for c in value):
        raise BrakePluginInvalid("制动服务地址无效")
    parsed = urlsplit(value)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.fragment or parsed.query or "\\" in value):
        raise BrakePluginInvalid("请输入无凭证、查询串和片段的 HTTP(S) 服务地址")
    if parsed.port is not None and not 1 <= parsed.port <= 65535:
        raise BrakePluginInvalid("制动服务端口无效")
    return parsed


def _origin(parsed):
    return (parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise BrakePluginInvalid("制动响应存在重复字段")
        result[key] = value
    return result


class RemoteBrakePlugin:
    # One physical request slot, including requests whose caller has timed out.
    # A delayed resolver or slow peer cannot accumulate work across frames/Runs.
    _inflight = threading.Lock()

    def __init__(self, endpoint, allowed_origins):
        self.target = _url(endpoint)
        if _origin(self.target) not in {_origin(_url(value)) for value in allowed_origins}:
            raise BrakePluginInvalid("制动服务地址未在网关 AW_HIL_BRAKE_SERVICE_ORIGINS 部署配置中登记")

    @classmethod
    def from_snapshot(cls, snapshot):
        params = snapshot.get("params", {})
        if "brakePlugin" not in params:
            return None
        plugin = params["brakePlugin"]
        if (not isinstance(plugin, dict) or set(plugin) != {"contractVersion", "transport", "endpoint"}
                or plugin["contractVersion"] != CONTRACT_VERSION or plugin["transport"] != "rest"):
            raise BrakePluginInvalid("制动插件类型或契约版本不支持")
        origins = os.environ.get("AW_HIL_BRAKE_SERVICE_ORIGINS", "http://127.0.0.1:9000,http://localhost:9000")
        allowed = [item.strip() for item in origins.split(",") if item.strip()]
        if any("AW_HIL_ALGORITHM_" + key in os.environ
               for key in ("URL", "CA_FILE", "CERT_FILE", "KEY_FILE", "TOKEN_FILE")):
            from .algorithm_client import ClusterBrakePlugin
            return ClusterBrakePlugin(plugin["endpoint"], allowed)
        return cls(plugin["endpoint"], allowed)

    def _submit(self, send):
        threading.Thread(target=send, name="brake-service-inference", daemon=True).start()

    def _post(self, body, deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise BrakePluginTimeout("制动算法已超过本帧截止时间")
        target = self.target
        factory = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
        connection = factory(target.hostname, target.port, timeout=remaining)
        try:
            connection.connect()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BrakePluginTimeout("制动服务连接超过本帧截止时间")
            connection.sock.settimeout(remaining)
            connection.request("POST", target.path or "/", body, headers={"Content-Type": "application/json", "Accept": "application/json"})
            response = connection.getresponse()
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                raise BrakePluginInvalid(f"制动服务未返回 HTTP 200 JSON（{response.status}）")
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise BrakePluginInvalid("制动响应不支持压缩编码")
            raw = response.read(MAX_REPLY_BYTES + 1)
            if len(raw) > MAX_REPLY_BYTES:
                raise BrakePluginInvalid("制动响应超过 16 KiB")
            return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        finally:
            connection.close()

    def __call__(self, request):
        deadline = time.monotonic() + request["deadlineAt"] - time.time()
        source = request["source"]
        if not request.get("algorithmVersionId") or any(source.get(key) is None for key in ("gatewayId", "worldId", "runRecordId")):
            raise BrakePluginInvalid("外部制动推理需要已绑定的网关、世界、Run 和算法版本")
        validate_braking_input(request)
        body = json.dumps(request, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
        if len(body) > MAX_REQUEST_BYTES:
            raise BrakePluginInvalid("制动请求超过 1 MiB")
        if not self._inflight.acquire(blocking=False):
            raise BrakePluginTimeout("上一帧网络请求仍在途，本帧未排队")
        done = threading.Event()
        result = {}

        def send():
            try:
                result["reply"] = self._post(body, deadline)
            except Exception as exc:
                result["error"] = exc
            finally:
                self._inflight.release()
                done.set()

        try:
            self._submit(send)
        except Exception:
            self._inflight.release()
            raise
        if not done.wait(max(0., deadline - time.monotonic())) or time.monotonic() > deadline:
            raise BrakePluginTimeout("制动服务响应超过本帧截止时间")
        if "error" in result:
            raise result["error"]
        reply = validate_braking_output(result["reply"], request)
        if time.monotonic() > deadline:
            raise BrakePluginTimeout("制动服务输出校验超过本帧截止时间")
        return reply
