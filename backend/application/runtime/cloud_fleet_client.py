"""Bounded, direct loopback transport for isolated CARLA VUT runs only."""
from __future__ import annotations

import hmac
from http.client import HTTPConnection, HTTPException
import json
import os
from urllib.parse import urlsplit
from uuid import UUID


IDS = ("V1", "V2", "V3", "V4")
CLOUD = "aw-hil.cloud-control/1"
POLICY = "aw-hil.cooperative/1"


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate response fields")
    return result


class CloudClient:
    """No redirects, environment proxies, retries or credentials in receipts."""
    def __init__(self, run_id, *, env=None):
        env = os.environ if env is None else env
        if env.get("AW_CLOUD_MODE") != "isolated":
            raise ValueError("Cloud fleet requires isolated mode")
        url = urlsplit(env.get("AW_CLOUD_URL", "http://127.0.0.1:18085"))
        if (url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port
                or url.username is not None or url.password is not None or url.path not in ("", "/")
                or url.query or url.fragment):
            raise ValueError("Cloud fleet requires the isolated loopback service")
        if not isinstance(run_id, str) or str(UUID(run_id)) != run_id or UUID(run_id).version != 4:
            raise ValueError("A canonical Run UUID4 is required")
        self._keys = {kind: env.get("AW_CLOUD_" + kind + "_KEY", "") for kind in ("ADMIN", "TEST", *IDS)}
        if (len(set(self._keys.values())) != len(self._keys)
                or env.get("AW_HIL_FLEET_KEY") in self._keys.values()
                or any(not 32 <= len(k) <= 4096 or not k.isascii() or not k.isprintable() or " " in k
                       for k in self._keys.values())):
            raise ValueError("Distinct credentials for the VUTs, operator and isolated injector are required")
        self._run = run_id
        self._connection = HTTPConnection("127.0.0.1", url.port, timeout=3)

    def close(self):
        self._connection.close()

    def _request(self, operation, payload=None):
        path = "/health" if payload is None else "/v1/runs/" + self._run + "/" + operation
        headers = {"Accept": "application/json"}
        if payload is not None:
            headers.update({"Content-Type": "application/json",
                            "Authorization": "Bearer " + self._keys["TEST" if operation == "inject" else "ADMIN"]})
        try:
            self._connection.request("GET" if payload is None else "POST", path,
                                     None if payload is None else _canonical(payload), headers)
            with self._connection.getresponse() as response:
                if response.status != 200 or response.headers.get_content_type() != "application/json":
                    raise ValueError("invalid cloud response")
                raw = response.read(65537)
                if len(raw) > 65536:
                    raise ValueError("oversize cloud response")
                body = json.loads(raw.decode("utf-8"), object_pairs_hook=_object)
                _canonical(body)  # reject non-finite JSON numbers
                if not isinstance(body, dict):
                    raise ValueError("response must be an object")
        except (OSError, HTTPException, ValueError, OverflowError, RecursionError):
            self.close()
            raise RuntimeError(f"Cloud {operation} was not confirmed; no retry") from None
        if payload is not None and (body.get("runId") != self._run or type(body.get("frame")) is not int
                                    or body["frame"] != payload["frame"]):
            raise RuntimeError("Cloud receipt does not match Run and native frame")
        return body

    def verify(self):
        health = self._request("health")
        if (health.get("status") != "ok" or health.get("mode") != "isolated"
                or health.get("cloudVersion") != CLOUD or health.get("policyVersion") != POLICY
                or health.get("productionAccepted") is not False):
            raise RuntimeError("Isolated cloud service or policy version was not verified")

    def _sign(self, kind, message):
        signature = hmac.new(self._keys[message["vutId"]].encode(),
                             _canonical([kind, self._run, message]), "sha256").hexdigest()
        return {kind: message, "signature": signature}

    def schedule(self, frame, timestamp, messages, injection):
        if injection is not None:
            reply = self._request("inject", {"frame": frame, **injection})
            if reply.get("accepted") is not True:
                raise RuntimeError("Isolated injection was not confirmed")
        return self._request("schedule", {"frame": frame, "timestampMs": timestamp,
                             "messages": [self._sign("bsm", row) for row in messages]})

    def acknowledge(self, frame, acks):
        reply = self._request("ack", {"frame": frame, "messages": [self._sign("ack", row) for row in acks]})
        actual = reply.get("acks")
        if (reply.get("accepted") is not True or not isinstance(actual, list) or len(actual) != len(acks)
                or any(not isinstance(row, dict) or row.get("applied") is not True
                       or type(row.get("frame")) is not int or type(row.get("speedMps")) not in (int, float)
                       for row in actual) or any(row not in actual for row in acks)):
            raise RuntimeError("Four applied VUT acknowledgements were not confirmed")
