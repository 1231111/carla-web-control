"""The v1 wire format. Authentication always covers the original numeric types."""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import HTTPException


VUTS = ("V1", "V2", "V3", "V4")
CLOUD = "aw-hil.cloud-control/1"
POLICY = "aw-hil.cooperative/1"
BSM = "aw-hil.bsm/1"
MAX_INT = 2**53 - 1
KINDS = ("position", "positionY", "speed", "timestamp", "duplicate", "delay",
         "drop", "reorder", "disconnect", "conflict")


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    mode: str
    admin_key: str = field(repr=False)
    car_keys: dict[str, str] = field(repr=False)
    test_key: str = field(default="", repr=False)
    ack_timeout_ms: int = 5000

    def __post_init__(self):
        if self.mode not in {"isolated", "production"} or set(self.car_keys) != set(VUTS):
            raise ValueError("configure AW_CLOUD_MODE and all four VUT keys")
        if self.mode == "production" and self.test_key:
            raise ValueError("production disallows AW_CLOUD_TEST_KEY")
        keys = [self.admin_key, *self.car_keys.values()]
        if self.mode == "isolated":
            keys.append(self.test_key)
        if len(set(keys)) != len(keys) or any(not re.fullmatch(r"[!-~]{32,4096}", key) for key in keys):
            raise ValueError("use distinct printable non-space ASCII keys of length 32..4096")
        if not 100 <= self.ack_timeout_ms <= 60_000:
            raise ValueError("invalid AW_CLOUD_ACK_TIMEOUT_MS")

    @classmethod
    def load(cls):
        return cls(Path(os.environ["AW_CLOUD_DATA_DIR"]).resolve(), os.environ["AW_CLOUD_MODE"],
                   os.environ["AW_CLOUD_ADMIN_KEY"], {v: os.environ[f"AW_CLOUD_{v}_KEY"] for v in VUTS},
                   os.getenv("AW_CLOUD_TEST_KEY", ""), int(os.getenv("AW_CLOUD_ACK_TIMEOUT_MS", "5000")))


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def check(ok, error="invalid_message", status=422):
    if not ok:
        raise HTTPException(status, error)


def fields(row, names):
    check(type(row) is dict and set(row) == set(names.split()), "invalid_fields")


def integer(value, lower=0, upper=MAX_INT):
    check(type(value) is int and lower <= value <= upper, "invalid_integer")


def number(value, lower, upper):
    check(type(value) in (int, float) and lower <= value <= upper and math.isfinite(value),
          "invalid_number")


def validate_plan(row):
    fields(row, "frame kind vutId step value")
    integer(row["frame"])
    integer(row["step"], 3)
    kind, value = row["kind"], row["value"]
    check(kind in KINDS and row["vutId"] in VUTS, "invalid_injection")
    if kind in ("position", "positionY"):
        number(value, -1e6, 1e6)
    elif kind == "speed":
        number(value, -1000, 1000)
    elif kind == "timestamp":
        integer(value)
    elif kind == "delay":
        integer(value, 1, 60000)
    else:
        number(value, 0, 0)


def verify_batch(settings: Settings, run_id: str, operation: str, body: dict):
    kind = "bsm" if operation == "schedule" else "ack"
    fields(body, "frame timestampMs messages" if kind == "bsm" else "frame messages")
    integer(body["frame"])
    if kind == "bsm":
        integer(body["timestampMs"])
    rows = body["messages"]
    check(type(rows) is list and len(rows) == len(VUTS), "four_messages_required")
    verified = {}
    for item in rows:
        fields(item, kind + " signature")
        message, signature = item[kind], item["signature"]
        fields(message, "vutId seq frame timestampMs x y speedMps yawDeg" if kind == "bsm"
               else "commandId vutId frame applied speedMps")
        vut = message["vutId"]
        check(vut in VUTS and vut not in verified, "invalid_vut")
        integer(message["frame"])
        if kind == "bsm":
            integer(message["seq"], 1)
            integer(message["timestampMs"])
            number(message["x"], -1e6, 1e6)
            number(message["y"], -1e6, 1e6)
            number(message["yawDeg"], -360, 360)
            number(message["speedMps"], -1000, 1000)
        else:
            check(type(message["commandId"]) is str and 1 <= len(message["commandId"]) <= 200
                  and type(message["applied"]) is bool, "invalid_ack")
            number(message["speedMps"], 0, 120)
        expected = hmac.digest(settings.car_keys[vut].encode(), encode([kind, run_id, message]), "sha256")
        check(type(signature) is str and re.fullmatch(r"[a-f0-9]{64}", signature)
              and hmac.compare_digest(signature, expected.hex()), "invalid_signature", 401)
        verified[vut] = message
    return {v: verified[v] for v in VUTS}
