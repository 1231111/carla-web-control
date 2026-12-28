"""HIL signal-map/device contracts; explicit power/safety, metres and radians."""
from __future__ import annotations
from copy import deepcopy
import math
import re
from pathlib import Path
from cluster_runtime.exam_contracts import ContractError, canonical_hash, identifier, keys, number, fail
from cluster_runtime.input_catalog import CATALOG

VERSION = "aw-hil.hil/1"
MAP_VERSION = "aw-hil.hil-signal-map/1"
OUTPUT_UNITS = {"throttle": "1", "brake": "1", "steer": "1"}

def validate_mapping(value):
    keys(value, {"version", "signals"}, field="signal map")
    identifier(value["version"], "mapping version")
    if type(value["signals"]) is not list or not 1 <= len(value["signals"]) <= 128: fail("invalid_mapping", "bounded signals required")
    seen, outputs = set(), set()
    for s in value["signals"]:
        keys(s, {"name", "direction", "inputId", "field", "unit", "scale", "offset", "min", "max"}, field="mapped signal")
        identifier(s["name"]); identifier(s["field"])
        if s["name"] in seen: fail("invalid_mapping", "duplicate signal name")
        seen.add(s["name"])
        number(s["scale"], -1e6, 1e6); number(s["offset"]); number(s["min"]); number(s["max"])
        if s["scale"] == 0 or s["min"] >= s["max"]: fail("invalid_mapping", "scale/range")
        if s["direction"] == "to-device":
            row = CATALOG.get(s["inputId"])
            if row is None or row["isGroundTruth"] or s["unit"] != row["unit"]: fail("invalid_mapping", "selected truth-free input and units required")
        elif s["direction"] == "from-device":
            if s["inputId"] is not None or s["field"] not in OUTPUT_UNITS or s["unit"] != OUTPUT_UNITS[s["field"]]: fail("invalid_mapping", "control signal field/units")
            if s["field"] in outputs: fail("invalid_mapping", "duplicate output mapping")
            outputs.add(s["field"])
        else: fail("invalid_mapping", "direction")
    if outputs != set(OUTPUT_UNITS): fail("invalid_mapping", "throttle/brake/steer readback mapping required")
    result = deepcopy(value);result["contractVersion"] = MAP_VERSION;result["sha256"] = canonical_hash(value)
    return result

def validate_device(value):
    keys(value, {"name", "model", "serialNumber", "firmwareVersion", "softwareVersion", "mappingVersion", "transport", "cycleMs", "timeoutMs", "power", "safety"}, field="HIL device")
    for key in ("name", "model", "serialNumber", "firmwareVersion", "softwareVersion", "mappingVersion"):identifier(value[key],key)
    number(value["cycleMs"], 1, 1000); number(value["timeoutMs"], 1, 30000)
    if value["timeoutMs"] < value["cycleMs"]:fail("invalid_device", "timeout less than cycle")
    keys(value["power"], {"voltageMin", "voltageMax", "temperatureMaxC"}, field="power")
    for key in ("voltageMin", "voltageMax"):number(value["power"][key], 0, 1000)
    number(value["power"]["temperatureMaxC"], -40, 200)
    if value["power"]["voltageMin"] >= value["power"]["voltageMax"]:fail("invalid_device","voltage range")
    keys(value["safety"], {"emergencyStopRequired", "interlockRequired", "heartbeatMs"}, field="safety")
    if value["safety"]["emergencyStopRequired"] is not True or value["safety"]["interlockRequired"] is not True:fail("unsafe_device","emergency stop and interlock required")
    number(value["safety"]["heartbeatMs"], 1, 10000)
    t=value["transport"]
    if type(t)is not dict:fail("invalid_transport","object required")
    if t.get("kind")=="ethernet":
        keys(t,{"kind","host","port","caFile","certFile","keyFile","tokenFile"},field="Ethernet transport")
        if type(t["host"])is not str or not re.fullmatch(r"[A-Za-z0-9.-]{1,200}",t["host"]):fail("invalid_transport","host")
        if type(t["port"])is not int or not 1<=t["port"]<=65535:fail("invalid_transport","port")
        for key in ("caFile","certFile","keyFile","tokenFile"):
            if type(t[key])is not str or not Path(t[key]).is_absolute():fail("invalid_transport",key)
    elif t.get("kind")=="can":
        keys(t,{"kind","channel","interface","bitrate"},{"encoding"},field="CAN transport")
        identifier(t["channel"]);identifier(t["interface"])
        if type(t["bitrate"])is not int or not 10000<=t["bitrate"]<=10000000:fail("invalid_transport","bitrate")
        if "encoding" in t:
            from .can_mapping import validate_can_mapping
            validate_can_mapping(t["encoding"])
    elif t.get("kind")=="fixture":keys(t,{"kind"},field="fixture transport")
    else:fail("invalid_transport","ethernet/can/fixture only")
    return deepcopy(value)
