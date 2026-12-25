"""Bounded registration-time ABI inspection. Never executes user code."""
import base64
import binascii
import hashlib
from io import BytesIO
import re

ABI = "aw-hil.brake-wasm/1"
MAX_MODULE_SIZE = 24 * 1024
NUMERIC_TYPES = {0x7C, 0x7D, 0x7E, 0x7F}


class Section(BytesIO):
    def byte(self):
        data = self.read(1)
        if not data:
            raise ValueError("brakePlugin: truncated WASM section")
        return data[0]

    def uint(self, limit=0xFFFFFFFF):
        result = 0
        for shift in (0, 7, 14, 21, 28):
            byte = self.byte()
            result |= (byte & 127) << shift
            if not byte & 128:
                if result <= limit:
                    return result
                break
        raise ValueError("brakePlugin: invalid or oversized WASM integer")

    def block(self):
        length = self.uint(MAX_MODULE_SIZE)
        value = self.read(length)
        if len(value) != length:
            raise ValueError("brakePlugin: truncated WASM block")
        return value

    def signature(self, limit):
        count = self.uint(limit)
        values = tuple(self.byte() for _ in range(count))
        if any(value not in NUMERIC_TYPES for value in values):
            raise ValueError("brakePlugin: unsupported WASM function value type")
        return values


def inspect_abi(raw):
    data = Section(raw)
    if data.read(8) != bytes.fromhex("0061736d01000000"):
        raise ValueError("brakePlugin: invalid WASM module header or version")
    types, functions, exports = [], [], {}
    memory = False
    bodies = 0
    order = (1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 10, 11)
    previous = -1
    while data.tell() < len(raw):
        section_id = data.byte()
        section = Section(data.block())
        if section_id == 0:
            section.block().decode("utf-8")  # custom section name
            continue
        if section_id not in order or order.index(section_id) <= previous:
            raise ValueError("brakePlugin: invalid, duplicate or out-of-order WASM section")
        previous = order.index(section_id)
        if section_id == 1:
            for _ in range(section.uint(256)):
                if section.byte() != 0x60:
                    raise ValueError("brakePlugin: only plain function signatures are allowed")
                types.append((section.signature(16), section.signature(1)))
        elif section_id == 2:
            if section.uint() != 0:
                raise ValueError("brakePlugin: WASM imports are forbidden")
        elif section_id == 3:
            functions = [section.uint() for _ in range(section.uint(256))]
            if any(index >= len(types) for index in functions):
                raise ValueError("brakePlugin: unknown WASM function type")
        elif section_id == 4:
            if section.uint(1):
                if section.byte() != 0x70 or section.uint() != 1:
                    raise ValueError("brakePlugin: table must be bounded private funcref")
                if section.uint(256) > section.uint(256):
                    raise ValueError("brakePlugin: invalid WASM table limits")
        elif section_id == 5:
            if section.uint() != 1 or section.uint() != 1:
                raise ValueError("brakePlugin: one private bounded 32-bit memory is required")
            if not 2 <= section.uint(16) <= section.uint(16):
                raise ValueError("brakePlugin: WASM memory range must be within 2–16 pages")
            memory = True
        elif section_id == 7:
            for _ in range(section.uint(256)):
                name, kind, index = section.block().decode("utf-8"), section.byte(), section.uint()
                if name in exports or kind not in (0, 2, 3):
                    raise ValueError("brakePlugin: duplicate or unsupported export")
                if kind == 0 and index >= len(functions) or kind == 2 and index != 0:
                    raise ValueError("brakePlugin: exported function/memory is undefined")
                exports[name] = kind, index
        elif section_id == 8:
            raise ValueError("brakePlugin: WASM start section is forbidden")
        elif section_id == 10:
            bodies = section.uint(256)
            for _ in range(bodies):
                body = section.block()
                if not body or body[-1] != 0x0B:
                    raise ValueError("brakePlugin: invalid WASM function body")
        else:
            # Full instruction/type validation is performed again by the gateway
            # WebAssembly engine before instantiation, never inside registration.
            continue
        if section.read(1):
            raise ValueError("brakePlugin: unexpected bytes after WASM section")
    if not memory or exports.get("memory") != (2, 0) or bodies != len(functions):
        raise ValueError("brakePlugin: missing WASM memory export or incomplete code")
    for name, signature in {"alloc": ((0x7F,), (0x7F,)), "brake": ((0x7F, 0x7F), (0x7E,))}.items():
        kind, index = exports.get(name, (None, None))
        if kind != 0 or types[functions[index]] != signature:
            raise ValueError(f"brakePlugin: invalid or missing {name} function signature")


def validate_wasm_plugin(plugin, contract_version):
    if (set(plugin) != {"contractVersion", "transport", "abi", "sha256", "moduleBase64"}
            or plugin["contractVersion"] != contract_version or plugin["transport"] != "wasm"
            or plugin["abi"] != ABI):
        raise ValueError("brakePlugin: unsupported WASM envelope, contract or ABI")
    digest, encoded = plugin["sha256"], plugin["moduleBase64"]
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("brakePlugin.sha256: lowercase SHA-256 digest required")
    if not isinstance(encoded, str) or not 0 < len(encoded) <= MAX_MODULE_SIZE * 4 // 3:
        raise ValueError("brakePlugin.moduleBase64: file must be at most 24 KiB")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("brakePlugin.moduleBase64: invalid Base64") from exc
    if base64.b64encode(raw).decode("ascii") != encoded or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("brakePlugin: Base64 must be canonical and match SHA-256")
    inspect_abi(raw)
