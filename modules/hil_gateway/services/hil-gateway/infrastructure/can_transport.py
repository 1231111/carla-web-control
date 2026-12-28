"""Bounded real python-can exchange from an explicit immutable bit mapping.

Every fragment echoes operation/request sequence; all identity strings are
explicit fixed-width UTF-8 segments, never truncated IDs or inferred DBC data.
"""
from copy import deepcopy
import math
import time

try:
    from ..contracts.can_mapping import (OPERATIONS, BOOL_PATHS, validate_can_mapping)
    from .device_transport import DeviceBlocked, DeviceFailure
except ImportError:
    from contracts.can_mapping import OPERATIONS, BOOL_PATHS, validate_can_mapping
    from infrastructure.device_transport import DeviceBlocked, DeviceFailure


def raw_number(value, signal):
    if type(value) is bool:
        value = int(value)
    if type(value) not in (int, float) or not math.isfinite(value):
        raise DeviceFailure("CAN numeric source missing/nonfinite: "+signal["path"])
    raw = (value-signal["offset"])/signal["scale"]
    rounded = round(raw)
    # Native timestamps are binary floating values. Allow declared microsecond
    # quantisation for simTime only; every other field must be representable.
    if signal["path"] != "header.simTimeSec" and not math.isclose(raw, rounded, abs_tol=1e-5, rel_tol=0):
        raise DeviceFailure("CAN value not representable at declared scale: "+signal["path"])
    width = signal["bitWidth"]
    low, high = (-(1 << (width-1)), (1 << (width-1))-1) if signal["signed"] else (0, (1 << width)-1)
    if not low <= rounded <= high:
        raise DeviceFailure("CAN numeric overflow: "+signal["path"])
    return rounded & ((1 << width)-1)


def _put(payload, signal, value):
    start, width = signal["bitOffset"], signal["bitWidth"]
    if signal["codec"] == "utf8":
        if type(value) is not str:
            raise DeviceFailure("CAN text source missing: "+signal["path"])
        raw = value.encode("utf8")
        if b"\x00" in raw or len(raw) > signal["textBytes"]:
            raise DeviceFailure("CAN text does not fit exact mapped identity: "+signal["path"])
        raw = raw.ljust(signal["textBytes"], b"\x00")
        payload[start//8:(start+width)//8] = raw[signal["textOffset"]:signal["textOffset"]+width//8]
        return
    raw = raw_number(value, signal)
    for i in range(width):
        bit = start+i
        if signal["byteOrder"] == "little":
            mask, active = 1 << (bit%8), raw & (1 << i)
        else:
            mask, active = 1 << (7-bit%8), raw & (1 << (width-1-i))
        if active:
            payload[bit//8] |= mask
        else:
            payload[bit//8] &= ~mask


def _get(payload, signal):
    start, width = signal["bitOffset"], signal["bitWidth"]
    if signal["codec"] == "utf8":
        return bytes(payload[start//8:(start+width)//8])
    raw = 0
    for i in range(width):
        bit = start+i
        active = payload[bit//8] & (1 << (bit%8 if signal["byteOrder"] == "little" else 7-bit%8))
        if active:
            raw |= 1 << (i if signal["byteOrder"] == "little" else width-1-i)
    if signal["signed"] and raw & (1 << (width-1)):
        raw -= 1 << width
    value = raw*signal["scale"]+signal["offset"]
    if not math.isfinite(value):
        raise DeviceFailure("CAN decoded nonfinite value")
    return value


def encode_message(spec, fields):
    payload = bytearray(spec["dlc"])
    for signal in spec["signals"]:
        _put(payload, signal, fields.get(signal["path"]))
    return bytes(payload)


def decode_messages(spec_payloads):
    """Decode complete fragments only; exact text identity is never guessed."""
    fields, segments = {}, {}
    for spec, payload in spec_payloads:
        for signal in spec["signals"]:
            path, value = signal["path"], _get(payload, signal)
            if signal["codec"] == "utf8":
                target = segments.setdefault(path, bytearray(signal["textBytes"]))
                start = signal["textOffset"]
                target[start:start+len(value)] = value
            else:
                if path in fields and fields[path] != value:
                    raise DeviceFailure("CAN fragment correlation conflict")
                fields[path] = value
    for path, raw in segments.items():
        body, _, tail = bytes(raw).partition(b"\x00")
        if any(tail):
            raise DeviceFailure("CAN UTF-8 identity contains non-padding bytes after NUL")
        try:
            fields[path] = body.decode("utf8", errors="strict")
        except UnicodeDecodeError:
            raise DeviceFailure("CAN identity UTF-8 invalid") from None
    return fields


class MappedCanDevice:
    def __init__(self, configuration, *, bus_factory=None, message_factory=None, clock=time.monotonic):
        self.configuration, self.clock = configuration, clock
        self.bus_factory, self.message_factory = bus_factory, message_factory
        self.bus, self.sequence = None, 0
        self.mapping = configuration.get("signalMapping")
        self.encoding = configuration["transport"].get("encoding")
        if self.encoding is not None:
            if self.mapping is None:
                raise DeviceBlocked("CAN requires the registered immutable signal map")
            validate_can_mapping(self.encoding, self.mapping)

    def _connect(self):
        if self.encoding is None:
            raise DeviceBlocked("CAN encoding map/DBC-derived approved layout missing")
        t = self.configuration["transport"]
        if self.bus_factory is None:
            try:
                import can
            except ImportError:
                raise DeviceBlocked("optional python-can is not installed") from None
            self.bus_factory, self.message_factory = can.Bus, can.Message
        if self.message_factory is None:
            raise DeviceBlocked("CAN message factory unavailable")
        try:
            self.bus = self.bus_factory(channel=t["channel"], interface=t["interface"], bitrate=t["bitrate"],
                fd=self.encoding["fd"], receive_own_messages=False)
            self.bus.set_filters([{"can_id": m["canId"], "can_mask": 0x1fffffff if m["isExtended"] else 0x7ff,
                "extended": m["isExtended"]} for m in self.encoding["messages"] if m["direction"] == "rx"])
        except Exception as error:
            self.close()
            raise DeviceBlocked("configured CAN interface unavailable: "+type(error).__name__) from None

    def exchange(self, operation, payload, timeout):
        if operation not in OPERATIONS or type(timeout) not in (int,float) or not 0 < timeout <= 30:
            raise DeviceFailure("invalid CAN operation/deadline")
        if self.bus is None:
            self._connect()
        self.sequence += 1
        deadline = self.clock()+timeout
        c = self.configuration
        fields = {"operation": OPERATIONS[operation], "requestSequence": self.sequence,
            "mappingVersion": c["mappingVersion"], "mappingSha256": self.mapping["sha256"]}
        if operation == "frame":
            fields.update({"header."+key: value for key,value in payload["header"].items()})
            fields.update({"signals."+key: value for key,value in payload["signals"].items()})
        tx = [m for m in self.encoding["messages"] if m["direction"] == "tx" and operation in m["operations"]]
        rx = [m for m in self.encoding["messages"] if m["direction"] == "rx" and operation in m["operations"]]
        try:
            # Drain only the finite queued stale input; a flooded bus fails
            # closed instead of spending the whole real-time frame draining.
            for _ in range(1024):
                if self.bus.recv(timeout=0) is None:
                    break
            else:
                raise DeviceFailure("CAN receive queue did not drain")
            for spec in tx:
                remaining = deadline-self.clock()
                if remaining <= 0:
                    raise DeviceFailure("CAN transmit deadline")
                data = encode_message(spec, fields)
                self.bus.send(self.message_factory(arbitration_id=spec["canId"], is_extended_id=spec["isExtended"],
                    is_fd=self.encoding["fd"], data=data), timeout=remaining)
            expected = {(m["canId"],m["isExtended"]): m for m in rx}
            received = {}
            while len(received) < len(expected):
                remaining = deadline-self.clock()
                if remaining <= 0:
                    raise DeviceFailure("CAN receive deadline; complete same-request fragments missing")
                message = self.bus.recv(timeout=remaining)
                if message is None:
                    raise DeviceFailure("CAN reply missing before deadline")
                address = (message.arbitration_id, message.is_extended_id)
                if address not in expected:
                    continue
                spec = expected[address]
                if (getattr(message,"is_error_frame",False) or getattr(message,"is_remote_frame",False)
                        or bool(getattr(message,"is_fd",False)) != self.encoding["fd"] or len(message.data) != spec["dlc"]):
                    raise DeviceFailure("CAN reply frame flags/length invalid")
                correlation = {s["path"]: _get(message.data,s) for s in spec["signals"] if s["path"] in {"operation","requestSequence"}}
                if correlation != {"operation":OPERATIONS[operation],"requestSequence":self.sequence}:
                    continue
                raw = bytes(message.data)
                if address in received and received[address] != raw:
                    raise DeviceFailure("conflicting CAN fragment for same request")
                received[address] = raw
            if self.clock() > deadline:
                raise DeviceFailure("CAN complete reply crossed the frame deadline")
            decoded = decode_messages([(spec,received[address]) for address,spec in expected.items()])
            if decoded["mappingVersion"] != c["mappingVersion"] or decoded["mappingSha256"] != self.mapping["sha256"]:
                raise DeviceFailure("CAN device mapping version/digest readback differs")
            if operation == "emergency-stop":
                if any(decoded[key] not in (0,1) for key in ("emergencyStop","applied")):
                    raise DeviceFailure("CAN emergency ACK is not boolean")
                return {"emergencyStop":bool(decoded["emergencyStop"]),"applied":bool(decoded["applied"])}
            status = {key[7:]:value for key,value in decoded.items() if key.startswith("status.")}
            for key in ("model","serialNumber","firmwareVersion","softwareVersion","mappingVersion"):
                if status.get(key) != c[key]:
                    raise DeviceFailure("CAN hardware identity/version readback differs: "+key)
            for path in BOOL_PATHS:
                if path.startswith("status."):
                    name = path[7:]
                    if status[name] not in (0,1):
                        raise DeviceFailure("CAN status boolean invalid")
                    status[name] = bool(status[name])
            for name in ("heartbeatSequence","faultCode"):
                if status[name] != int(status[name]) or status[name] < 0:
                    raise DeviceFailure("CAN counter/fault code invalid")
                status[name] = int(status[name])
            status["faultCodes"] = [] if status.pop("faultCode") == 0 else ["can-device-fault"]
            if c["transport"]["interface"].lower() in {"virtual", "virtualcan", "udp_multicast"}:
                status["fixtureOnly"] = True
            if operation == "check":
                return status
            header = deepcopy(payload["header"])
            for name in ("contractVersion","runId","vehicleId","frameId","simTimeSec","deadlineMs"):
                actual, expected_value = decoded["header."+name], header[name]
                if name == "simTimeSec":
                    matched = math.isclose(actual,expected_value,abs_tol=1e-6,rel_tol=0)
                else:
                    matched = actual == expected_value
                if not matched:
                    raise DeviceFailure("CAN device native-frame echo differs: "+name)
                # Only native time is normalized after the declared wire
                # microsecond tolerance check.  Every other field is returned
                # from the decoded device fragments, not filled from request.
                header[name] = expected_value if name == "simTimeSec" else int(actual) if name == "frameId" else actual
            return {"header":header,"status":status,"signals":{k[8:]:v for k,v in decoded.items() if k.startswith("signals.")}}
        except DeviceFailure:
            self.close()
            raise
        except Exception as error:
            self.close()
            raise DeviceFailure("CAN exchange not confirmed: "+type(error).__name__) from None

    def close(self):
        if self.bus is not None:
            try:
                self.bus.shutdown()
            except Exception:
                pass
            self.bus = None
