"""Content addressed ActorAsset files, separate from XODR/XOSC source files."""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

MAX_ASSET_BYTES = 16 * 1024 * 1024
MIN_ASSET_BYTES = 20
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def validate_glb(raw: bytes) -> None:
    if not isinstance(raw, bytes) or not MIN_ASSET_BYTES <= len(raw) <= MAX_ASSET_BYTES:
        raise ValueError("Actor 资产原件须为 20 字节至 16 MiB")
    if raw[:4] != b"glTF" or int.from_bytes(raw[4:8], "little") != 2:
        raise ValueError("仅支持自包含 glTF 2.0 二进制原件")
    declared = int.from_bytes(raw[8:12], "little")
    if declared != len(raw):
        raise ValueError("glTF 原件长度与文件头不一致")
    offset = 12
    chunks: list[bytes] = []
    while offset < len(raw):
        if offset + 8 > len(raw):
            raise ValueError("glTF chunk 头不完整")
        length = int.from_bytes(raw[offset:offset + 4], "little")
        kind = raw[offset + 4:offset + 8]
        offset += 8
        if length > len(raw) - offset:
            raise ValueError("glTF chunk 超出文件边界")
        content = raw[offset:offset + length]
        offset += length
        if kind == b"JSON":
            chunks.append(content)
    if not chunks:
        raise ValueError("glTF 原件缺少 JSON chunk")
    import json
    try:
        doc = json.loads(chunks[0].rstrip(b" \t\r\n\0").decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("glTF JSON chunk 无法解析") from exc
    if doc.get("asset", {}).get("version") != "2.0":
        raise ValueError("glTF asset.version 必须为 2.0")
    if "buffers" in doc and any("uri" in row for row in doc["buffers"]):
        raise ValueError("禁止引用外部 buffer，资产必须自包含")
    if "images" in doc and any("uri" in row for row in doc["images"]):
        raise ValueError("禁止引用外部纹理，资产必须自包含")


class ActorAssetFileStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def path(self, digest: str) -> Path:
        if not SHA_RE.fullmatch(digest):
            raise ValueError("资产摘要格式无效")
        return self.root / f"{digest}.glb"

    def write(self, raw: bytes, expected: str | None = None) -> str:
        validate_glb(raw)
        digest = hashlib.sha256(raw).hexdigest()
        if expected is not None and digest != expected:
            raise ValueError("资产原件摘要不一致")
        path = self.path(digest)
        self.root.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            raise RuntimeError("资产原件路径不能是符号链接")
        if path.exists():
            self.read(digest)
            return digest
        fd, temporary = tempfile.mkstemp(dir=str(self.root), prefix=f".{digest}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush(); os.fsync(stream.fileno())
            os.replace(temporary, path)
        except BaseException:
            try: os.unlink(temporary)
            except OSError: pass
            raise
        return digest

    def read(self, digest: str) -> bytes:
        path = self.path(digest)
        if path.is_symlink() or not path.is_file():
            raise FileNotFoundError(digest)
        raw = path.read_bytes()
        actual = hashlib.sha256(raw).hexdigest()
        if actual != digest:
            raise RuntimeError("asset_hash_mismatch")
        validate_glb(raw)
        return raw

    def delete(self, digest: str) -> None:
        path = self.path(digest)
        if path.exists(): path.unlink()
