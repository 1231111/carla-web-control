"""Explicit CAN bit layout; no inferred DBC, IDs, byte order or device identity."""
from copy import deepcopy
import re
from cluster_runtime.exam_contracts import keys, number, identifier

CAN_VERSION = "aw-hil.hil-can-map/1"
OPERATIONS = {"check": 1, "frame": 2, "emergency-stop": 3}
STATUS_PATHS = {"status."+name for name in ("model", "serialNumber", "firmwareVersion", "softwareVersion", "mappingVersion",
    "powered", "heartbeatSequence", "voltage", "temperatureC", "faultCode", "emergencyStop", "interlock", "signalReadback",
    "emergencyStopTestPassed", "fixtureOnly")}
FRAME_PATHS = {"header."+name for name in ("contractVersion", "runId", "vehicleId", "frameId", "simTimeSec", "deadlineMs")}
TEXT_PATHS = {"mappingVersion", "mappingSha256", "header.contractVersion", "header.runId", "header.vehicleId"} | {"status."+name for name in
    ("model", "serialNumber", "firmwareVersion", "softwareVersion", "mappingVersion")}
BOOL_PATHS = {"status."+name for name in ("powered", "emergencyStop", "interlock", "signalReadback", "emergencyStopTestPassed", "fixtureOnly")} | {"emergencyStop", "applied"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_can_mapping(value, signal_mapping=None):
    keys(value, {"contractVersion", "version", "fd", "messages"}, field="CAN mapping")
    require(value["contractVersion"] == CAN_VERSION and type(value["fd"]) is bool, "CAN mapping version/fd flag required")
    identifier(value["version"])
    messages = value["messages"]
    require(type(messages) is list and 2 <= len(messages) <= 512, "bounded explicit CAN messages required")
    names, addresses = set(), set()
    paths = {(direction, operation): {} for direction in ("tx", "rx") for operation in OPERATIONS}
    declared_units = {"operation": "code", "requestSequence": "count", "mappingVersion": "utf8", "mappingSha256": "utf8",
        "header.contractVersion": "utf8", "header.runId": "utf8", "header.vehicleId": "utf8", "header.frameId": "frame",
        "header.simTimeSec": "s", "header.deadlineMs": "ms",
        "status.heartbeatSequence": "count", "status.voltage": "V", "status.temperatureC": "degC", "status.faultCode": "code"}
    declared_units.update({path: "utf8" for path in TEXT_PATHS})
    declared_units.update({path: "bool" for path in BOOL_PATHS})
    allowed_signals = {}
    if signal_mapping:
        require(value["version"] == signal_mapping["version"], "CAN and signal mapping versions differ")
        allowed_signals = {"signals."+s["name"]: s for s in signal_mapping["signals"]}
        declared_units.update({path: s["unit"] for path, s in allowed_signals.items()})
    for message in messages:
        keys(message, {"name", "canId", "isExtended", "dlc", "direction", "operations", "signals"}, field="CAN message")
        identifier(message["name"])
        require(message["name"] not in names, "duplicate CAN message name")
        names.add(message["name"])
        require(type(message["isExtended"]) is bool and type(message["canId"]) is int
            and 0 <= message["canId"] <= (0x1fffffff if message["isExtended"] else 0x7ff), "invalid CAN arbitration ID")
        require(type(message["dlc"]) is int and message["dlc"] in ({1,2,3,4,5,6,7,8,12,16,20,24,32,48,64} if value["fd"] else set(range(1,9))), "invalid CAN/CAN-FD payload size")
        require(message["direction"] in {"tx", "rx"} and type(message["operations"]) is list and bool(message["operations"])
            and len(set(message["operations"])) == len(message["operations"]) and set(message["operations"]) <= OPERATIONS.keys(), "CAN operations/direction invalid")
        require(type(message["signals"]) is list and bool(message["signals"]) and len(message["signals"]) <= 128, "CAN signal list invalid")
        occupied, message_paths = set(), set()
        for signal in message["signals"]:
            keys(signal, {"path", "bitOffset", "bitWidth", "byteOrder", "signed", "scale", "offset", "unit", "codec", "textOffset", "textBytes"}, field="CAN signal")
            path = signal["path"]
            require(type(path) is str and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,190}", path), "CAN signal path invalid")
            require(type(signal["bitOffset"]) is int and type(signal["bitWidth"]) is int and 0 <= signal["bitOffset"]
                and 1 <= signal["bitWidth"] <= 512 and signal["bitOffset"]+signal["bitWidth"] <= message["dlc"]*8, "CAN signal bit range invalid")
            require(signal["byteOrder"] in {"little", "big"} and type(signal["signed"]) is bool, "CAN byte order/signedness required")
            number(signal["scale"], -1e12, 1e12); number(signal["offset"], -1e12, 1e12)
            require(signal["scale"] != 0 and signal["codec"] in {"number", "utf8"}, "CAN scale/codec invalid")
            require((path in declared_units and signal["unit"] == declared_units[path])
                or signal_mapping is None and path.startswith("signals.") and type(signal["unit"]) is str,
                "CAN field/unit is not declared by the exact signal map")
            bits = set(range(signal["bitOffset"], signal["bitOffset"]+signal["bitWidth"]))
            # Bit offsets count from LSB in little and MSB in big. Mixing these
            # in one payload would make overlap checks ambiguous; forbid it.
            require(not occupied.intersection(bits), "CAN signal bits overlap")
            occupied.update(bits);message_paths.add(path)
            if signal["codec"] == "utf8":
                require(path in TEXT_PATHS and signal["bitOffset"]%8 == 0 and signal["bitWidth"]%8 == 0
                    and type(signal["textOffset"]) is int and type(signal["textBytes"]) is int
                    and 1 <= signal["textBytes"] <= 192 and 0 <= signal["textOffset"]
                    and signal["textOffset"]+signal["bitWidth"]//8 <= signal["textBytes"]
                    and signal["scale"] == 1 and signal["offset"] == 0 and signal["signed"] is False, "CAN text segmentation invalid")
            else:
                require(path not in TEXT_PATHS and signal["textOffset"] is None and signal["textBytes"] is None
                    and signal["bitWidth"] <= 64, "CAN numeric mapping invalid")
            if path in {"operation", "requestSequence"}:
                require(signal["codec"] == "number" and signal["scale"] == 1 and signal["offset"] == 0
                    and signal["signed"] is False and signal["bitWidth"] >= (2 if path == "operation" else 16), "CAN per-message correlation invalid")
            if path == "header.simTimeSec":
                require(signal["scale"] > 0 and signal["scale"] <= 1e-6, "CAN native time resolution must be at most one microsecond")
            if path in BOOL_PATHS:
                require(signal["codec"] == "number" and signal["scale"] == 1 and signal["offset"] == 0
                    and signal["signed"] is False, "CAN boolean mapping must be explicit 0/1")
            for operation in message["operations"]:
                paths[message["direction"], operation].setdefault(path, []).append(signal)
        require(len({s["byteOrder"] for s in message["signals"]}) == 1, "CAN message must use one explicit bit-numbering convention")
        require({"operation", "requestSequence"} <= message_paths, "every CAN fragment must carry operation and request sequence")
        for operation in message["operations"]:
            address = (message["direction"], operation, message["canId"], message["isExtended"])
            require(address not in addresses, "duplicate CAN message address in operation")
            addresses.add(address)
    for (direction, operation), fields in paths.items():
        required = {"operation", "requestSequence", "mappingVersion", "mappingSha256"}
        if operation == "frame":
            required |= FRAME_PATHS
        if direction == "rx":
            required |= {"emergencyStop", "applied"} if operation == "emergency-stop" else STATUS_PATHS
        if signal_mapping and operation == "frame":
            required |= {path for path, s in allowed_signals.items() if s["direction"] == ("to-device" if direction == "tx" else "from-device")}
        require(required <= fields.keys(), "CAN operation lacks mandatory header/status/control signals: "+direction+"/"+operation)
        for path, rows in fields.items():
            if rows[0]["codec"] == "utf8":
                total = rows[0]["textBytes"]
                coverage = []
                for signal in rows:
                    require(signal["textBytes"] == total, "CAN text total length differs")
                    coverage.extend(range(signal["textOffset"], signal["textOffset"]+signal["bitWidth"]//8))
                require(sorted(coverage) == list(range(total)), "CAN text field has missing/duplicate fragments")
            elif path not in {"operation", "requestSequence"}:
                require(len(rows) == 1, "CAN numeric field duplicated")
    return deepcopy(value)
