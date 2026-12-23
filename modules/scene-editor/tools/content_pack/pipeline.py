"""Read-only admission for a release-matched CARLA content-pack build.

The CARLA CLI can copy files and cook an already-authored UE plugin. It does
not convert FBX/GLB into CARLA vehicle/walker classes. This adapter therefore
has no generic guess-based importer. A trusted type profile and import adapter
must be installed before it can emit a build plan; absent those, it blocks.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

_checker_path = Path(__file__).resolve().parents[1] / 'modeling_import.py'
_checker_spec = importlib.util.spec_from_file_location('awhil_content_modeling_import', _checker_path)
_checker = importlib.util.module_from_spec(_checker_spec)
_checker_spec.loader.exec_module(_checker)
validate_candidate = _checker.validate_candidate

SHA = re.compile(r'^[0-9a-f]{64}$')
CONFIG_KEYS = {'carlaRoot', 'unrealRoot', 'uproject', 'releaseMetadata',
               'importAdapter', 'importAdapterSha256', 'platform', 'configuration'}


def _file(path):
    return (Path(path).is_absolute() and Path(path).is_file()
            and not Path(path).is_symlink()) if path else False


def _hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def probe_toolchain(config):
    config = config if type(config) is dict else {}
    checks = []
    missing = sorted(set(config) - CONFIG_KEYS)
    checks.append({'code': 'fixed-config-shape', 'passed': not missing,
                   'detail': '受信构建配置字段已核对' if not missing else '不支持的构建配置字段：' + ','.join(missing)})
    root = Path(config.get('carlaRoot', '')) if config.get('carlaRoot') else None
    version = (root / 'VERSION') if root else None
    packtool = (root / 'Tools/carla_pack.py') if root else None
    pack_ok = bool(version and packtool and version.is_file() and packtool.is_file()
                   and not version.is_symlink() and not packtool.is_symlink())
    version_text = version.read_text(encoding='utf-8', errors='replace') if pack_ok else ''
    checks.append({'code': 'carla-1.0-release', 'passed': pack_ok and
                   'Carla git hash:' in version_text and 'UnrealEngine git hash:' in version_text,
                   'detail': 'CARLA 1.0 VERSION与carla_pack.py已找到；需单独匹配目标包metadata' if pack_ok
                             else '缺少固定CARLA运行版根目录、VERSION或发行包carla_pack.py'})
    ue_root = config.get('unrealRoot')
    project = config.get('uproject')
    editor = Path(ue_root) / 'Engine/Binaries/Win64/UnrealEditor-Cmd.exe' if ue_root else None
    uat = Path(ue_root) / 'Engine/Build/BatchFiles/RunUAT.bat' if ue_root else None
    checks.append({'code': 'ue-editor-uat-project', 'passed': bool(editor and uat and _file(editor) and _file(uat)
                   and _file(project) and Path(project).suffix.lower() == '.uproject'),
                   'detail': '匹配UE Editor-Cmd/UAT及uproject均存在' if editor and uat and _file(editor) and _file(uat) and _file(project)
                             else '缺少本机UE Editor-Cmd、RunUAT或CarlaUnreal.uproject；CARLA Shipping EXE不能Cook资产'})
    base = config.get('releaseMetadata')
    checks.append({'code': 'exact-base-release-metadata', 'passed': _file(base),
                   'detail': '已有CARLA 1.0匹配release metadata' if _file(base)
                             else '未找到与本机CARLA 1.0对应的*-release-metadata.tar.gz或发行Resources'})
    adapter = config.get('importAdapter')
    expected = config.get('importAdapterSha256')
    adapter_ok = bool(_file(adapter) and isinstance(expected, str) and SHA.fullmatch(expected)
                      and _hash(adapter) == expected)
    checks.append({'code': 'semantic-asset-import-adapter', 'passed': adapter_ok,
                   'detail': '按sha256固定的车/人/灯UE语义导入适配器已部署' if adapter_ok
                             else '没有已核验的FBX→UE父类/组件/PhysicsAsset/动画蓝图映射适配器；不能把carla_pack --asset当作模型导入'})
    checks.append({'code': 'windows-platform-lock', 'passed': config.get('platform') == 'Win64',
                   'detail': '目标平台锁为Win64' if config.get('platform') == 'Win64'
                             else '本任务必须锁Win64，禁止默认Linux内容包'})
    checks.append({'code': 'cook-target-lock', 'passed': config.get('configuration') in ('Shipping', 'Development'),
                   'detail': '配置与Cook目标已明确' if config.get('configuration') in ('Shipping', 'Development')
                             else '内容包Cook配置缺失或无效'})
    return {'schemaVersion': 'aw-hil.carla-build-toolchain/1', 'checks': checks,
            'ready': all(row['passed'] for row in checks), 'targetCarlaVersion': '1.0',
            'targetPlatform': 'Win64', 'carlaRoot': str(root) if root else None,
            'carlaPackSha256': _hash(packtool) if pack_ok else None,
            'ueEditorFound': bool(editor and _file(editor)), 'uprojectFound': _file(project),
            'baseReleaseFound': _file(base), 'importAdapterSha256': expected if adapter_ok else None,
            'engineVerified': False, 'productionAccepted': False}


def plan_build(package, delivery, profile, config, output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    blockers = []
    candidate = None
    try:
        candidate = validate_candidate(package, delivery=delivery)
    except Exception as exc:
        blockers.append({'code': 'published-model-package', 'detail': str(exc)[:500]})
    toolchain = probe_toolchain(config)
    blockers += [{'code': row['code'], 'detail': row['detail']} for row in toolchain['checks'] if not row['passed']]
    supported_kind = candidate and {'vehicle': 'vehicle', 'person': 'pedestrian', 'traffic-light': 'traffic-light'}.get(candidate['kind'])
    if not isinstance(profile, dict) or not supported_kind:
        blockers.append({'code': 'type-import-profile', 'detail': '只接受已核验且与模型种类精确匹配的UE profile'})
    else:
        if profile.get('kind') != supported_kind or not profile.get('blueprintId'):
            blockers.append({'code': 'profile-blueprint', 'detail': 'profile的Actor种类/目标蓝图ID不匹配或未核验'})
        if profile.get('approvedAssetSha256') != candidate['packageSha256']:
            blockers.append({'code': 'profile-asset-pin', 'detail': 'profile必须锁定此精确资产/制作包摘要'})
        if profile.get('assetType') != candidate['kind']:
            blockers.append({'code': 'profile-asset-type', 'detail': 'profile须将发布模型种类映射到本机UE目标类型'})
    plan = {'schemaVersion': 'aw-hil.carla-content-build-plan/1', 'status': 'BLOCKED' if blockers else 'READY',
            'packageSha256': _hash(package) if _file(package) else None,
            'candidate': candidate, 'toolchain': toolchain, 'profile': profile if not blockers else None,
            'blockers': blockers, 'writeStarted': False,
            'engineVerified': False, 'productionAccepted': False}
    canonical = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    plan['planSha256'] = hashlib.sha256(canonical).hexdigest()
    path = output / 'build-plan.json'
    if path.exists():
        raise FileExistsError('Immutable build plan already exists; new job directory required')
    path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding='utf-8')
    return {**plan, 'planPath': str(path)}


def execute_build(plan_path):
    plan_path = Path(plan_path)
    if not plan_path.is_absolute() or not _file(plan_path):
        return {'status': 'BLOCKED', 'error': '受信构建计划不存在', 'engineVerified': False, 'productionAccepted': False}
    plan = json.loads(plan_path.read_text(encoding='utf-8'))
    claimed = plan.pop('planSha256', None)
    raw = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    plan['planSha256'] = claimed
    if claimed != hashlib.sha256(raw).hexdigest() or plan.get('status') != 'READY':
        return {'status': 'BLOCKED', 'error': '构建计划阻断或摘要不符，未启动UE/Cook', 'engineVerified': False, 'productionAccepted': False}
    return {'status': 'BLOCKED', 'error': 'UE语义导入器执行器未被独立核验；未启动UE/Cook，不产生蓝图',
            'engineVerified': False, 'productionAccepted': False}
