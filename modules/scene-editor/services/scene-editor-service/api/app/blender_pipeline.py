"""Bounded trusted local Blender invocation and single-shot platform registration."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import time
import zipfile
import zlib
from urllib.parse import quote

import httpx
from .schemas import ActorAsset, Collision, Dimensions
from .asset_routes import CONTRACT as PLATFORM_CONTRACT, unique
from .tool_process import MAX_OUTPUT, run_process

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools/blender"
MAX_SOURCE_BYTES = 128 * 1024 * 1024
MAX_ARTIFACT_BYTES = 256 * 1024 * 1024
TIMEOUT_S = 300
MAX_JSON_BYTES = 1024 * 1024
STOP_TIMEOUT_S = 15
PROBE_TIMEOUT_S = 5
LOCKED_VERSION = "4.5.18 LTS"
LOCKED_BUILD = "4b433dc91dcc"
LOCKED_EXECUTABLE_SHA256 = "8959b9801e03f57181df777b851119c82259820bc765e43754bffb0468b4254f"
_SLOT = threading.BoundedSemaphore(1)


class BlenderUnavailable(RuntimeError): pass
class BlenderBusy(RuntimeError): pass
class BlenderCleanupUnknown(RuntimeError):
    """The process tree may still own inputs; keep its quota and directory."""

    def __init__(self, message, *, process=None):
        super().__init__(message)
        self.process = process

class RegistrationUnknown(RuntimeError): pass
class RegistrationRejected(ValueError): pass


def profile_path(profile_id: str) -> Path:
    if not isinstance(profile_id, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", profile_id):
        raise ValueError("资产制作配置编号无效")
    path = TOOLS / "profiles" / f"{profile_id}.json"
    if not path.is_file() or path.is_symlink():
        raise BlenderUnavailable("未部署此资产制作配置")
    return path


def blender_executable() -> Path:
    """Nominal byte admission only. Readiness additionally requires a real probe."""
    configured = os.environ.get("SCENE_EDITOR_BLENDER", "")
    path = Path(configured)
    if not configured or not path.is_absolute() or not path.is_file() or path.is_symlink():
        raise BlenderUnavailable("Blender 4.5.18 LTS 未接入，请配置 SCENE_EDITOR_BLENDER")
    try:
        lock, _ = _json_file(TOOLS / "blender-lock.json", 256 * 1024)
        if (lock.get("version") != LOCKED_VERSION or lock.get("build") != LOCKED_BUILD
                or lock.get("platform") != "Windows x64"
                or lock.get("executableSha256") != LOCKED_EXECUTABLE_SHA256):
            raise BlenderUnavailable("Blender 版本锁与已核版本、构建或摘要不一致")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != lock["executableSha256"]:
            raise BlenderUnavailable("Blender 可执行文件与核验摘要不一致")
    except (OSError, ValueError, RuntimeError) as exc:
        if isinstance(exc, BlenderUnavailable): raise
        raise BlenderUnavailable("Blender 版本锁或可执行文件不可读") from exc
    return path.resolve()


def _environment():
    # No user Python/Blender preload or arbitrary caller environment is inherited.
    return {key: os.environ[key] for key in ("PATH", "SystemRoot", "TEMP", "TMP", "TMPDIR") if key in os.environ}


def _process_summary(process):
    summary = {key: process.get(key) for key in ("status", "exitCode", "cleanupConfirmed", "durationMs", "detail")}
    for key in ("stdout", "stderr"):
        raw = process.get(key, "").encode("utf-8")
        summary[key] = raw[:8192].decode("utf-8", "replace")
        summary[key + "Bytes"] = len(raw)
        summary[key + "Sha256"] = hashlib.sha256(raw).hexdigest()
        summary[key + "Truncated"] = len(raw) > 8192
    return summary


async def _probe_owned(executable, *, cancelled=None, timeout=PROBE_TIMEOUT_S):
    """Caller holds _SLOT. A lost native cleanup keeps the probe directory."""
    directory = Path(tempfile.mkdtemp(prefix="awhil-blender-probe-"))
    cleanup = False
    try:
        process = await run_process([str(executable), "--version"], cwd=directory,
                                    timeout=timeout, max_output=64 * 1024,
                                    cancel_event=cancelled, env=_environment())
        cleanup = process.get("cleanupConfirmed") is True
        lines = [line.strip() for line in process.get("stdout", "").splitlines()]
        ready = (cleanup and process.get("status") == "ran" and process.get("exitCode") == 0
                 and lines.count("Blender " + LOCKED_VERSION) == 1
                 and lines.count("build hash: " + LOCKED_BUILD) == 1
                 and "build platform: Windows" in lines and "build type: Release" in lines)
        return {"status": "ready" if ready else "unavailable", "version": LOCKED_VERSION if ready else None,
                "build": LOCKED_BUILD if ready else None, "cleanupConfirmed": cleanup,
                "executableSha256": LOCKED_EXECUTABLE_SHA256, "probe": _process_summary(process),
                "detail": "锁定文件摘要及实际版本构建已核验" if ready else "Blender 真实版本探针失败或构建不匹配",
                **({"preservedArtifactDirectory": str(directory)} if not cleanup else {})}
    finally:
        if cleanup: shutil.rmtree(directory)


async def blender_status():
    """A real, bounded version probe shares the same single process quota."""
    if not _SLOT.acquire(blocking=False):
        return {"status": "busy", "version": None, "cleanupConfirmed": True,
                "detail": "资产制作执行槽繁忙或先前清理未确认，未启动额外探针"}
    release = True
    try:
        executable = await asyncio.to_thread(blender_executable)
        release = False
        evidence = await _probe_owned(executable)
        release = evidence.get("cleanupConfirmed") is True
        return evidence
    except BlenderUnavailable as exc:
        return {"status": "unavailable", "version": None, "cleanupConfirmed": True, "detail": str(exc)}
    except (OSError, RuntimeError, ValueError):
        return {"status": "unavailable", "version": None, "cleanupConfirmed": release,
                "detail": "Blender 版本探针或资源清理未确认，禁止执行"}
    finally:
        if release: _SLOT.release()


def _json_file(path, limit=MAX_JSON_BYTES):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise RuntimeError("制作 JSON 原件缺失、链接或超限")
    with path.open('rb') as stream: raw = stream.read(limit + 1)
    if len(raw) > limit: raise RuntimeError("制作 JSON 原件超限")
    try:
        value = json.loads(raw, object_pairs_hook=unique,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError('非有限数字')))
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise RuntimeError("制作 JSON 含无效字段、重复键或非有限数字") from exc
    if type(value) is not dict: raise RuntimeError("制作 JSON 须为对象")
    pending = [(value, 0)]
    while pending:
        item, depth = pending.pop()
        if depth > 64: raise RuntimeError('制作 JSON 嵌套超过上限')
        if type(item) in (int, float) and not -1.7976931348623157e308 <= item <= 1.7976931348623157e308:
            raise RuntimeError('制作 JSON 含非有限数字')
        if type(item) is dict: pending.extend((v, depth + 1) for v in item.values())
        elif type(item) is list: pending.extend((v, depth + 1) for v in item)
    return value, hashlib.sha256(raw).hexdigest()


def _artifact(path, limit):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise RuntimeError("制作产物缺失、链接、为空或超限")
    with path.open('rb') as stream: digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return {'fileName': path.name, 'sha256': digest, 'bytes': path.stat().st_size}


def validate_package(output, report, *, kind, source_sha256, profile):
    """Bind every deliverable to one versioned report, source and audited profile."""
    output, report, profile = Path(output), Path(report), Path(profile)
    profile_doc, profile_sha = _json_file(profile, 256 * 1024)
    receipt, _ = _json_file(report)
    manifest_path = output.with_suffix('.manifest.json')
    manifest, _ = _json_file(manifest_path)
    lock, _ = _json_file(TOOLS / 'blender-lock.json', 256 * 1024)
    if (receipt.get('schemaVersion') != 'aw-hil.blender-report/1'
            or manifest.get('schemaVersion') != 'aw-hil.blender-manifest/1'
            or receipt.get('status') != 'passed' or manifest.get('status') != 'passed'):
        raise RuntimeError('制作报告或清单契约不符')
    if any(doc.get(key) is not False for doc in (receipt, manifest) for key in ('engineVerified', 'productionAccepted')):
        raise RuntimeError('制作报告或清单不得宣称引擎或生产验收通过')
    expected = {'kind': kind, 'sourceSha256': source_sha256, 'profileSha256': profile_sha,
                'license': profile_doc.get('license'), 'blender': lock.get('version'),
                'engineVerified': False, 'productionAccepted': False}
    for key, value in expected.items():
        if key not in receipt or key not in manifest or receipt[key] != value or manifest[key] != value:
            raise RuntimeError('制作报告、清单与源或配置不一致：' + key)
    for key, model in (('dimensions', Dimensions), ('collision', Collision)):
        try: model.model_validate(receipt.get(key))
        except ValueError as exc: raise RuntimeError('制作报告缺少有效尺寸或碰撞证据') from exc
        if receipt.get(key) != manifest.get(key): raise RuntimeError('制作清单与报告物理规格不一致')
    if (profile_doc.get('schemaVersion') != 'aw-hil.blender-profile/1'
            or profile_doc.get('kind') != kind or profile_doc.get('sourceSha256') != source_sha256
            or receipt.get('executableSha256') != lock.get('executableSha256')):
        raise RuntimeError('制作审核配置或可执行文件身份不一致')
    for key, value in manifest.items():
        if key not in ('schemaVersion', 'artifacts', 'materialBindings', 'glTFMaterials') and receipt.get(key) != value:
            raise RuntimeError('制作清单与报告共同证据不一致：' + key)
    paths = {'preview': output, 'fbx': output.with_suffix('.fbx'), 'manifest': manifest_path}
    actual = {role: _artifact(path, MAX_SOURCE_BYTES if role == 'preview' else MAX_JSON_BYTES if role == 'manifest' else MAX_ARTIFACT_BYTES)
              for role, path in paths.items()}
    if receipt.get('artifacts') != actual or manifest.get('artifacts') != {k: actual[k] for k in ('preview', 'fbx')}:
        raise RuntimeError('制作产物文件名、字节数或摘要未完整绑定')
    if receipt.get('outputSha256') != actual['preview']['sha256'] or receipt.get('fbxSha256') != actual['fbx']['sha256']:
        raise RuntimeError('制作产物摘要与报告顶层摘要不一致')
    return receipt


def package_candidate(output, report, archive, *, kind, source_sha256, profile, cancelled=None):
    """Write bounded members then reopen, check CRC, exact inventory and all bytes."""
    output, report, archive = Path(output), Path(report), Path(archive)
    receipt = validate_package(output, report, kind=kind, source_sha256=source_sha256, profile=profile)
    paths = [output, output.with_suffix('.fbx'), output.with_suffix('.manifest.json'), report]
    expected = {p.name: _artifact(p, MAX_SOURCE_BYTES if p == output else MAX_ARTIFACT_BYTES) for p in paths}
    if sum(item['bytes'] for item in expected.values()) > MAX_ARTIFACT_BYTES:
        raise RuntimeError('候选包解压总量超过 256 MiB，未确认交付')
    def check_cancelled():
        if cancelled is not None and cancelled.is_set(): raise RuntimeError('候选包制作已取消')
    try:
        with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED) as package:
            for path in paths:
                with path.open('rb') as source, package.open(path.name, 'w') as target:
                    while chunk := source.read(64 * 1024):
                        check_cancelled(); target.write(chunk)
                        if archive.stat().st_size > MAX_ARTIFACT_BYTES: raise RuntimeError('候选包超过 256 MiB')
        if archive.stat().st_size > MAX_ARTIFACT_BYTES: raise RuntimeError('候选包超过 256 MiB')
        with zipfile.ZipFile(archive) as package:
            if package.namelist() != list(expected): raise RuntimeError('候选包成员清单不完整或重复')
            for name, original in expected.items():
                info = package.getinfo(name)
                if info.file_size != original['bytes'] or info.flag_bits & 1: raise RuntimeError('候选包成员长度或编码不符')
                digest, size = hashlib.sha256(), 0
                with package.open(name) as source:
                    while chunk := source.read(64 * 1024):
                        check_cancelled(); digest.update(chunk); size += len(chunk)
                        if size > original['bytes']: raise RuntimeError('候选包成员解压超限')
                if size != original['bytes'] or digest.hexdigest() != original['sha256']:
                    raise RuntimeError('候选包成员 CRC、字节数或摘要不一致')
        return receipt
    except (zipfile.BadZipFile, zlib.error) as exc:
        archive.unlink(missing_ok=True)
        raise RuntimeError('候选包压缩流或 CRC 复验失败') from exc
    except BaseException:
        archive.unlink(missing_ok=True)
        raise


def candidate_bundle(path, expected_glb, target):
    """Independently verify a retained bundle before attempting authority writes."""
    path = Path(path)
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= MAX_ARTIFACT_BYTES:
        raise ValueError('候选资产包缺失、链接或超过 256 MiB')
    with path.open('rb') as source: raw = source.read(MAX_ARTIFACT_BYTES + 1)
    if len(raw) > MAX_ARTIFACT_BYTES: raise ValueError('候选资产包超过 256 MiB')
    names = {'candidate.glb': MAX_SOURCE_BYTES, 'candidate.fbx': MAX_ARTIFACT_BYTES,
             'candidate.manifest.json': MAX_JSON_BYTES, 'report.json': MAX_JSON_BYTES}
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members = archive.infolist()
            if len(members) != 4 or {m.filename for m in members} != set(names): raise ValueError('资产包必须包含固定且唯一的四个成员')
            originals = {}
            for member in members:
                if member.flag_bits & 1 or not 0 < member.file_size <= names[member.filename]: raise ValueError('资产包成员加密、为空或超限')
                with archive.open(member) as source: content = source.read(names[member.filename] + 1)
                if len(content) != member.file_size or len(content) > names[member.filename]: raise ValueError('资产包成员字节数不一致')
                originals[member.filename] = content
        def document(name):
            value = json.loads(originals[name], object_pairs_hook=unique,
                               parse_constant=lambda _: (_ for _ in ()).throw(ValueError('非有限数字')))
            if type(value) is not dict: raise ValueError('资产包 JSON 须为对象')
            return value
        receipt, manifest = document('report.json'), document('candidate.manifest.json')
        if (receipt.get('schemaVersion') != 'aw-hil.blender-report/1'
                or manifest.get('schemaVersion') != 'aw-hil.blender-manifest/1'
                or any(doc.get('status') != 'passed' or doc.get('engineVerified') is not False
                       or doc.get('productionAccepted') is not False for doc in (receipt, manifest))):
            raise ValueError('资产包报告或清单契约无效')
        if originals['candidate.glb'] != expected_glb: raise ValueError('资产包 GLB 与待登记原件不一致')
        for key in ('kind', 'sourceSha256', 'profileSha256', 'license', 'blender', 'dimensions', 'collision'):
            if key not in receipt or key not in manifest or receipt[key] != manifest[key]:
                raise ValueError('资产包报告与清单缺少共同制作身份或物理证据')
        artifact = lambda name: {'fileName': name, 'sha256': hashlib.sha256(originals[name]).hexdigest(), 'bytes': len(originals[name])}
        expected = {'preview': artifact('candidate.glb'), 'fbx': artifact('candidate.fbx'), 'manifest': artifact('candidate.manifest.json')}
        if receipt.get('artifacts') != expected or manifest.get('artifacts') != {k: expected[k] for k in ('preview', 'fbx')}:
            raise ValueError('资产包原件摘要或字节数未完整绑定')
        if receipt.get('outputSha256') != expected['preview']['sha256'] or receipt.get('fbxSha256') != expected['fbx']['sha256']:
            raise ValueError('资产包顶层摘要与原件不一致')
        for key, value in manifest.items():
            if key not in ('schemaVersion', 'artifacts', 'materialBindings', 'glTFMaterials') and receipt.get(key) != value:
                raise ValueError('资产包清单与报告证据不一致')
        if (receipt.get('kind') != target['kind'] or receipt.get('dimensions') != target['dimensions']
                or receipt.get('collision') != target['collision']):
            raise ValueError('资产登记种类、尺寸或碰撞与制作证据不一致')
        for key in ('profileSha256', 'sourceSha256'):
            if not isinstance(receipt.get(key), str) or not re.fullmatch('[0-9a-f]{64}', receipt[key]): raise ValueError('资产包缺少制作源或配置身份')
        descriptor = {'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw),
                      'previewSha256': expected['preview']['sha256'], 'fbxSha256': expected['fbx']['sha256'],
                      'manifestSha256': expected['manifest']['sha256'], 'profileSha256': receipt['profileSha256'],
                      'sourceSha256': receipt['sourceSha256']}
        return raw, descriptor
    except (zipfile.BadZipFile, zlib.error, UnicodeError, RecursionError, KeyError, TypeError) as exc:
        raise ValueError('候选资产包结构、CRC 或内容无效') from exc


def export(kind: str, source: str, output: str, report: str, *, profile_id: str | None = None,
           cancelled: threading.Event | None = None):
    """Paths are CLI-only. HTTP callers must supply bytes to a private job directory."""
    if kind not in {"vehicle", "pedestrian", "traffic-light"}:
        raise ValueError("未支持此资产制作类型")
    source_path = Path(source)
    if not source_path.is_file(): raise ValueError("资产原件缺失")
    if source_path.is_symlink() or source_path.suffix.lower() not in (".glb", ".fbx"):
        raise ValueError("资产原件只支持 GLB 或 FBX")
    source_path = source_path.resolve()
    if not 0 < source_path.stat().st_size <= MAX_SOURCE_BYTES:
        raise ValueError("资产原件须为 1 字节至 128 MiB")
    output_path, report_path = Path(output).absolute(), Path(report).absolute()
    if output_path.suffix.lower() != ".glb" or output_path.parent != report_path.parent:
        raise ValueError("输出 GLB 和报告必须位于同一制作目录")
    outputs = [output_path, output_path.with_suffix(".fbx"), output_path.with_suffix(".manifest.json"), report_path]
    if any(p.exists() or p.is_symlink() for p in outputs):
        raise ValueError("制作输出已存在，拒绝覆盖已确认产物")
    executable, profile = blender_executable(), profile_path(profile_id or kind)
    if not _SLOT.acquire(blocking=False): raise BlenderBusy("资产制作执行槽已满")
    release = True
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + TIMEOUT_S
        release = False
        try:
            tool = asyncio.run(_probe_owned(executable, cancelled=cancelled, timeout=min(PROBE_TIMEOUT_S, TIMEOUT_S)))
        except BaseException as exc:
            raise BlenderCleanupUnknown('Blender 版本探针未交还清理回执，保留输入及执行槽') from exc
        if type(tool) is not dict:
            raise BlenderCleanupUnknown('Blender 版本探针回执无效，保留输入及执行槽')
        release = tool.get('cleanupConfirmed') is True
        if not release:
            raise BlenderCleanupUnknown('Blender 版本探针进程树清理未确认，保留输入及执行槽', process=tool)
        if cancelled is not None and cancelled.is_set():
            raise RuntimeError('Blender 制作已取消，未确认导出')
        if tool.get('status') != 'ready':
            if (tool.get('probe') or {}).get('status') == 'timeout':
                raise TimeoutError('Blender 真实版本探针超时，未确认导出')
            raise BlenderUnavailable(tool.get('detail') or 'Blender 真实版本探针未通过')
        remaining = deadline - time.monotonic()
        if remaining <= 0: raise TimeoutError('Blender 制作总时限已到')
        command = [sys.executable, '-I', '-B', str(TOOLS / 'run.py'), '--blender', str(executable),
                   '--kind', kind, '--profile', str(profile), '--source', str(source_path),
                   '--output', str(output_path), '--report', str(report_path)]
        release = False
        try:
            process = asyncio.run(run_process(command, cwd=output_path.parent, timeout=remaining,
                                              cancel_event=cancelled, max_output=MAX_OUTPUT, env=_environment()))
        except BaseException as exc:
            raise BlenderCleanupUnknown('Blender 制作未交还清理回执，保留输入及执行槽') from exc
        if type(process) is not dict:
            raise BlenderCleanupUnknown('Blender 制作进程回执无效，保留输入及执行槽')
        release = process.get('cleanupConfirmed') is True
        if not release:
            raise BlenderCleanupUnknown('Blender 制作进程树清理未确认，保留输入及执行槽', process=_process_summary(process))
        if process.get('status') == 'timeout': raise TimeoutError('Blender 制作超时，未确认导出')
        if process.get('status') == 'cancelled' or cancelled is not None and cancelled.is_set():
            raise RuntimeError('Blender 制作已取消，未确认导出')
        if process.get('status') == 'output-limit': raise RuntimeError('Blender 单路日志超过512 KiB，制作已停止')
        if process.get('status') != 'ran': raise RuntimeError('Blender 进程未正常结束，未确认导出')
        result, _ = _json_file(report_path)
        if process.get('exitCode') != 0 or result.get('status') != 'passed':
            message = result.get('message') or 'Blender 检查或导出未通过'
            if result.get('classification') == 'unavailable': raise BlenderUnavailable(message)
            if result.get('classification') == 'timeout': raise TimeoutError(message)
            raise ValueError(message)
        receipt = validate_package(output_path, report_path, kind=kind,
                                   source_sha256=hashlib.sha256(source_path.read_bytes()).hexdigest(), profile=profile)
        if cancelled is not None and cancelled.is_set():
            raise RuntimeError('Blender 产物复验期间已取消，未确认导出')
        # Add bounded orchestration evidence after independently verifying the
        # tool report. Neither an exit code nor this probe is model approval.
        receipt['toolExecution'] = {'tool': tool, 'process': _process_summary(process)}
        staged_report = report_path.with_suffix('.execution.json')
        staged_owned = False
        try:
            with staged_report.open('x', encoding='utf-8') as stream:
                staged_owned = True
                json.dump(receipt, stream, ensure_ascii=False, allow_nan=False, indent=2)
                stream.write('\n')
            _json_file(staged_report)
            staged_report.replace(report_path)
        finally:
            if staged_owned: staged_report.unlink(missing_ok=True)
        verified = validate_package(output_path, report_path, kind=kind,
                                    source_sha256=hashlib.sha256(source_path.read_bytes()).hexdigest(), profile=profile)
        if cancelled is not None and cancelled.is_set():
            raise RuntimeError('Blender 产物复验期间已取消，未确认导出')
        return verified
    finally:
        if release: _SLOT.release()


def register_candidate(output: str, asset: dict, *, platform_url: str, user: str,
                       timeout: float = 15, transport=None, authorization: str | None = None,
                       bundle: str | None = None) -> dict:
    """One total network deadline covers upload, registration and both readbacks."""
    if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,127}", user):
        raise ValueError("需要可信用户身份")
    if not math.isfinite(timeout) or timeout <= 0: raise ValueError("资产登记超时须为有限正数")
    model = ActorAsset.model_validate(asset)
    target = model.model_dump(mode="json", exclude_none=True)
    path = Path(output)
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= MAX_SOURCE_BYTES:
        raise ValueError("资产候选原件缺失或超限")
    raw = path.read_bytes(); digest = hashlib.sha256(raw).hexdigest()
    if model.source.sha256 != digest: raise ValueError("导出资产摘要与登记契约不一致")
    bundle_raw, bundle_info = candidate_bundle(bundle, raw, target) if bundle is not None else (None, None)
    headers = {"X-AW-User": user, "Accept-Encoding": "identity"}
    if authorization: headers["Authorization"] = authorization
    base = "/api/v1/resources/actor-assets"
    encoded_id = quote(model.assetId, safe='')
    async def exchange():
        async def call(client, method, path, *, limit=MAX_JSON_BYTES, binary=False, **kwargs):
            async with client.stream(method, path, **kwargs) as response:
                if response.headers.get('content-encoding', 'identity').lower() != 'identity':
                    raise RegistrationUnknown('主平台返回非约定压缩流，未确认登记')
                content = bytearray()
                async for part in response.aiter_bytes():
                    if len(content) + len(part) > limit: raise RegistrationUnknown('主平台回执超出大小上限')
                    content.extend(part)
                if binary and response.status_code == 200:
                    return httpx.Response(200, headers=response.headers, content=bytes(content))
                if response.headers.get('content-type', '').split(';')[0] != 'application/json':
                    raise RegistrationUnknown('主平台回执类型无效')
                envelope = json.loads(content, object_pairs_hook=unique,
                                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('非有限数字')))
                if type(envelope) is not dict or envelope.get('contract') != PLATFORM_CONTRACT or type(envelope.get('code')) is not int:
                    raise RegistrationUnknown('主平台回执契约无效')
                if response.status_code != 200:
                    if (method != 'GET' and 400 <= response.status_code < 500
                            and envelope['code'] == response.status_code and envelope.get('outcomeUnknown') is False):
                        raise RegistrationRejected(f'主平台明确拒绝资产请求（{response.status_code}）')
                    raise RegistrationUnknown('资产请求结果未知，请核对主平台，禁止自动重发')
                if envelope['code'] != 0 or type(envelope.get('data')) is not dict:
                    raise RegistrationUnknown('主平台成功回执未确认')
                return envelope['data']
        def verify_asset(row, *, writing=False):
            stored = ActorAsset.model_validate({key: row.get(key) for key in ActorAsset.model_fields}).model_dump(mode='json', exclude_none=True)
            versions = row.get('versionNumbers')
            if (stored != target or row.get('available') is not True or row.get('status') != 'active'
                    or row.get('availabilityError') is not None or type(versions) is not list
                    or any(type(v) is not int for v in versions) or versions != list(range(1, len(versions) + 1))
                    or model.version not in versions or writing and row.get('storageVerified') is not True):
                raise RegistrationUnknown('资产独立读回与提交文档、版本或状态不一致')
            return stored
        def verify_original(original, expected, digest, mime):
            if (original.headers.get('content-type', '').split(';')[0] != mime
                    or original.headers.get('etag') != f'"{digest}"' or original.content != expected
                    or hashlib.sha256(original.content).hexdigest() != digest):
                raise RegistrationUnknown('资产原件或制作包独立读回不一致')
        try:
            async with asyncio.timeout(timeout):
                async with httpx.AsyncClient(base_url=platform_url.rstrip('/'), timeout=timeout,
                                             transport=transport, follow_redirects=False, headers=headers) as client:
                    uploaded = await call(client, 'POST', base + '/files', content=raw, headers={
                        'Content-Type': 'model/gltf-binary', 'X-Asset-Sha256': digest})
                    if uploaded.get('sha256') != digest or uploaded.get('bytes') != len(raw) or uploaded.get('storageVerified') is not True:
                        raise RegistrationUnknown('资产上传落盘回执未确认，禁止自动重发')
                    submission = {'asset': target}
                    if bundle_info is not None:
                        verify_original(await call(client, 'GET', f'{base}/files/{digest}', limit=len(raw), binary=True), raw, digest, 'model/gltf-binary')
                        bundle_sha = bundle_info['sha256']
                        uploaded_bundle = await call(client, 'POST', base + '/bundles', content=bundle_raw, headers={
                            'Content-Type': 'application/zip', 'X-Asset-Sha256': bundle_sha})
                        if (uploaded_bundle.get('sha256') != bundle_sha or uploaded_bundle.get('bytes') != len(bundle_raw)
                                or uploaded_bundle.get('storageVerified') is not True):
                            raise RegistrationUnknown('制作包上传落盘回执未确认')
                        verify_original(await call(client, 'GET', f'{base}/bundles/{bundle_sha}', limit=len(bundle_raw), binary=True),
                                        bundle_raw, bundle_sha, 'application/zip')
                        submission['bundleSha256'] = bundle_sha
                    verify_asset(await call(client, 'POST', base, json=submission), writing=True)
                    metadata = await call(client, 'GET', f'{base}/{encoded_id}', params={'version': model.version})
                    stored = verify_asset(metadata)
                    original = await call(client, 'GET', f'{base}/{encoded_id}/versions/{model.version}/files/{digest}',
                                          limit=len(raw), binary=True)
                    verify_original(original, raw, digest, 'model/gltf-binary')
                    if bundle_info is not None:
                        fixed = f'{base}/{encoded_id}/versions/{model.version}/bundles/{bundle_info["sha256"]}'
                        expected = {**bundle_info, 'url': fixed, 'available': True, 'availabilityError': None}
                        if metadata.get('productionBundle') != expected: raise RegistrationUnknown('制作包版本绑定或可用状态读回不一致')
                        verify_original(await call(client, 'GET', fixed, limit=len(bundle_raw), binary=True),
                                        bundle_raw, bundle_info['sha256'], 'application/zip')
                    return {'asset': stored, 'sha256': digest, 'storageVerified': True, 'engineVerified': False,
                            **({'productionBundle': expected} if bundle_info is not None else {})}
        except RegistrationRejected: raise
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError, RecursionError) as exc:
            raise RegistrationUnknown('资产登记结果未知，请核对主平台，禁止自动重发') from exc
    try: asyncio.get_running_loop()
    except RuntimeError: return asyncio.run(exchange())
    raise RuntimeError('同步资产登记须在 CLI 或工作线程调用，禁止阻塞 API 事件循环')
