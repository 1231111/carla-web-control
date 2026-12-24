"""Admission for immutable, already-cooked CARLA 1.0 content packs.

This module never imports source models, extracts archives or contacts CARLA.
The configured directory must be visible at the same path on the server host.
"""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re

from .execution_kernel import ExecutionNotApplied

MAX_MANIFEST = 2 * 1024 * 1024
MAX_FILES = 4096
MAX_PACK_BYTES = 16 * 1024**3
SHA = re.compile(r"[0-9a-f]{64}")
PACK_FIELDS = {"relativePath", "manifestSha256", "targetCarlaVersion", "baseRelease", "name", "version"}


def fail(code, message, status=409):
    raise ExecutionNotApplied(code, message, status)


def relative_path(value):
    if (not isinstance(value, str) or not 0 < len(value) <= 1024 or "\\" in value or ":" in value
            or any(ord(char) < 32 for char in value)):
        fail("invalid_content_pack_path", "Content pack paths must be normalized relative paths", 400)
    path = PurePosixPath(value)
    if path.is_absolute() or path.as_posix() != value or any(part in {".", "..", ""} for part in path.parts):
        fail("invalid_content_pack_path", "Content pack path is outside the configured root", 400)
    return path


def _file(root, relative):
    path = root.joinpath(*relative_path(relative).parts)
    # Resolve before every read; disallow symlinks/junctions even when they point
    # back inside the root, so a native loader cannot see a different tree.
    cursor = root
    for part in relative_path(relative).parts:
        cursor = cursor / part
        if cursor.is_symlink() or getattr(cursor, "is_junction", lambda: False)():
            fail("content_pack_link_forbidden", "Content packs cannot contain links")
    try:
        path.resolve(strict=True).relative_to(root.resolve(strict=True))
    except (OSError, ValueError):
        fail("content_pack_file_missing", "A declared content pack file is missing")
    if not path.is_file() or path.stat().st_nlink != 1:
        fail("content_pack_link_forbidden", "Content pack entries must be ordinary unlinked files")
    return path


def read_json(raw):
    def unique(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result
    def invalid(_value):
        raise ValueError("non-finite number")
    try:
        return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)
    except (ValueError, UnicodeError, RecursionError):
        fail("invalid_content_pack_manifest", "Manifest must be finite JSON without duplicate keys", 422)


def file_hash(path, guard=lambda: None):
    digest, size = sha256(), 0
    with path.open("rb") as stream:
        initial = os.fstat(stream.fileno())
        while chunk := stream.read(1024 * 1024):
            guard()
            size += len(chunk)
            if size > MAX_PACK_BYTES:
                fail("content_pack_too_large", "Content pack exceeds its byte budget", 413)
            digest.update(chunk)
        after = os.fstat(stream.fileno())
    current = path.stat()
    signature = lambda info: (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    if signature(initial) != signature(after) or signature(after) != signature(current):
        fail("content_pack_changed", "Content pack changed while it was verified")
    return digest.hexdigest(), size


def validate_pack(root: Path | None, descriptor, *, base_release, platform, native_version, guard=lambda: None):
    if root is None:
        fail("content_pack_root_unconfigured", "The server content pack root is not configured", 503)
    if (type(descriptor) is not dict or set(descriptor) != PACK_FIELDS
            or not SHA.fullmatch(str(descriptor.get("manifestSha256", "")))):
        fail("invalid_content_pack", "An exact cooked content pack descriptor is required", 400)
    for key in ("targetCarlaVersion", "baseRelease", "name", "version"):
        if not isinstance(descriptor[key], str) or not 0 < len(descriptor[key]) <= 128:
            fail("invalid_content_pack", "Content pack identity fields must be bounded strings", 400)
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", descriptor["name"]):
        fail("invalid_content_pack", "Invalid Unreal plugin name", 400)
    relative = relative_path(descriptor["relativePath"])
    if relative.suffix.lower() in {".fbx", ".glb", ".gltf", ".blend", ".obj", ".zip", ".gz"}:
        fail("content_pack_cook_required", "Raw models and archives require the Unreal import/Cook pipeline", 422)
    root = Path(root).resolve(strict=True)
    pack = root.joinpath(*relative.parts)
    # Check all path components through the existing ordinary-file guard.
    manifest_path = _file(root, relative.as_posix() + "/carla-pack.json")
    if manifest_path.stat().st_size > MAX_MANIFEST:
        fail("content_pack_manifest_too_large", "Manifest exceeds 2 MiB", 413)
    raw = manifest_path.read_bytes()
    if sha256(raw).hexdigest() != descriptor["manifestSha256"]:
        fail("content_pack_digest_mismatch", "Cooked manifest bytes differ from the frozen SHA-256", 422)
    manifest = read_json(raw)
    required = {"name", "version", "carla_version", "base_release", "engine", "platform", "maps", "catalogs", "files"}
    if not isinstance(manifest, dict) or not required <= manifest.keys():
        fail("content_pack_cook_required", "The official cooked carla-pack.json fields are required", 422)
    if (manifest["name"] != descriptor["name"] or manifest["version"] != descriptor["version"]
            or manifest["base_release"] != descriptor["baseRelease"]
            or manifest["carla_version"] != descriptor["targetCarlaVersion"]):
        fail("content_pack_identity_mismatch", "Manifest identity differs from the frozen descriptor", 422)
    if not base_release or base_release != descriptor["baseRelease"]:
        fail("content_pack_base_mismatch", "Pack must match the installed CARLA BaseRelease stamp", 422)
    # The official release tool writes "1.0"; CARLA's matching native SDK
    # reports "1.0.0". Only these two exact supported spellings are aliases.
    if native_version not in {'1.0','1.0.0'} or descriptor['targetCarlaVersion'] not in {'1.0','1.0.0'}:
        fail("content_pack_version_mismatch", "Pack target must match the native CARLA 1.0 version", 422)
    allowed_platforms = {'Windows','Win64'} if platform in {'Windows','Win64'} else {platform}
    if manifest["platform"] not in allowed_platforms:
        fail("content_pack_platform_mismatch", "Pack target platform differs from this server", 422)
    if (type(manifest["engine"]) is not dict or not manifest["engine"].get("version")
            or type(manifest["maps"]) is not list or type(manifest["catalogs"]) is not list
            or type(manifest["files"]) is not dict or not 0 < len(manifest["files"]) <= MAX_FILES):
        fail("content_pack_cook_required", "A built pack with engine metadata and file checksums is required", 422)
    files, total = manifest["files"], 0
    if not any(path.lower().endswith(".pak") for path in files):
        fail("content_pack_cook_required", "No cooked Unreal pak is declared", 422)
    for path, digest in files.items():
        relative_path(path)
        if path.lower().endswith((".fbx", ".glb", ".gltf", ".blend", ".obj", ".py", ".dll", ".exe")):
            fail("content_pack_cook_required", "Only a content-only cooked pack is accepted", 422)
        if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            fail("invalid_content_pack_manifest", "Official SHA-256 file records are required", 422)
        actual, size = file_hash(_file(pack, path), guard)
        total += size
        if total > MAX_PACK_BYTES:
            fail("content_pack_too_large", "Aggregate content pack bytes exceed the budget", 413)
        if "sha256:" + actual != digest:
            fail("content_pack_file_mismatch", "A cooked pack file differs from its manifest", 422)
    declared = set(files) | {"carla-pack.json"}
    actual = set()
    for path in pack.rglob("*"):
        guard()
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            fail("content_pack_link_forbidden", "Content packs cannot contain links")
        if path.is_file():
            actual.add(path.relative_to(pack).as_posix())
            if len(actual) > MAX_FILES + 1:
                fail("content_pack_too_many_files", "Content pack contains too many files", 413)
    if actual != declared:
        fail("content_pack_undeclared_file", "Cooked content pack has undeclared or missing files", 422)
    guard()
    if manifest_path.read_bytes() != raw:
        fail("content_pack_changed", "Cooked manifest changed during verification")
    return pack, {**descriptor, "platform": platform, "engine": manifest["engine"], "fileCount": len(files),
                  "totalBytes": total}
