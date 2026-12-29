"""Publish the versioned wire contract into the platform release, without source imports.

The editor owns these contracts. Generated service snapshots are verified by SHA256;
edit the source and republish deliberately, never edit a generated copy.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[3]
FILES = {
    "schemas.py": "authoring_schema_v1.py",
    "documents.py": "authoring_document_v1.py",
    "asset_frames.py": "actor_asset_frames.py",
    "road_material_binding.py": "authoring_road_material_binding.py",
    "authoring_run_contract.py": "authoring_run_contract_v1.py",
    "authoring_run_contract_v2.py": "authoring_run_contract_v2.py",
    "official_scene_contract.py": "official_scene_contract.py",
}
PLATFORM_FILES = {
    "schemas.py": "modules/platform/services/platform-api/modules/platform/modules/scenarios/contracts/authoring_schema_v1.py",
    "documents.py": "modules/platform/services/platform-api/modules/platform/modules/scenarios/domain/authoring_document_v1.py",
    "asset_frames.py": "modules/platform/services/platform-api/modules/platform/modules/resource_library/domain/actor_asset_frames.py",
    "road_material_binding.py": "modules/platform/services/platform-api/modules/platform/modules/tasks/domain/authoring_road_material_binding.py",
    "authoring_run_contract.py": "modules/platform/services/platform-api/modules/platform/modules/tasks/contracts/authoring_run_contract_v1.py",
    "authoring_run_contract_v2.py": "modules/platform/services/platform-api/modules/platform/modules/tasks/contracts/authoring_run_contract_v2.py",
    "official_scene_contract.py": "modules/platform/services/platform-api/modules/platform/modules/scenarios/contracts/official_scene_contract.py",
}
BANNER = "# Published aw-hil.scene-document/1 contract. DO NOT EDIT; use tools/publish-contract.py.\n"
V2_BANNER = "# Published aw-hil.authoring-plan/2 contract. DO NOT EDIT; use tools/publish-contract.py.\n"


def publish_native_map(check=False):
    source = MODULE / 'api/app/native_map_contract.py'
    target = ROOT / 'cluster_runtime/native_map_geometry.py'
    raw = source.read_text(encoding='utf-8').encode('utf-8')
    payload = b'# Published aw-hil.native-map-preview/1. DO NOT EDIT; use tools/publish-contract.py.\n' + raw
    manifest = {'contract': 'aw-hil.native-map-preview/1', 'source': str(source.relative_to(ROOT)).replace('\\', '/'),
                'sourceSha256': hashlib.sha256(raw).hexdigest(), 'published': str(target.relative_to(ROOT)).replace('\\', '/'),
                'publishedSha256': hashlib.sha256(payload).hexdigest()}
    path = MODULE / 'contracts/native-map-preview-v1.manifest.json'
    encoded = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    if check:
        if not target.is_file() or target.read_bytes() != payload or not path.is_file() or path.read_bytes() != encoded:
            raise ValueError('原生地图预览发布合同或摘要清单过期')
    else:
        target.write_bytes(payload)
        path.write_bytes(encoded)
    return manifest


def publish(check=False):
    rows = {}
    runtime_payloads = {}
    for source, target in FILES.items():
        raw = (MODULE / "api/app" / source).read_text(encoding="utf-8")
        body = raw.replace("from .schemas import ", "from .authoring_schema_v1 import ").replace("from .asset_frames import ", "from .actor_asset_frames import ")
        if source == "authoring_run_contract_v2.py":
            body = body.replace("from .authoring_run_contract import ", "from .authoring_run_contract_v1 import ")
        banner = ("# Published aw-hil.official-scene-plan/1 contract. DO NOT EDIT; use tools/publish-contract.py.\n"
                  if source == "official_scene_contract.py" else V2_BANNER if source == "authoring_run_contract_v2.py" else BANNER)
        runtime_payloads[source] = (banner + body).encode("utf-8")
        # Platform modules receive their own versioned snapshot. Runtime
        # snapshots keep their existing local imports and never import S1's
        # management modules or the editor's source tree.
        body = body.replace("from .authoring_schema_v1 import ",
                            "from modules.platform.modules.scenarios.contracts.authoring_schema_v1 import ")
        body = body.replace("from .actor_asset_frames import validate_frame",
                            "from modules.platform.modules.resource_library.api.ports import actor_asset_frames as _port_resource_library_actor_asset_frames\n"
                            "validate_frame = _port_resource_library_actor_asset_frames.validate_frame")
        body = body.replace("from .authoring_run_contract_v1 import ",
                            "from modules.platform.modules.tasks.contracts.authoring_run_contract_v1 import ")
        published = (banner + body).encode("utf-8")
        destination = ROOT / PLATFORM_FILES[source]
        if check:
            if not destination.is_file() or destination.read_bytes() != published:
                raise ValueError(f"契约发布快照过期：{target}")
        else:
            destination.write_bytes(published)
        rows[source] = {"sourceSha256": hashlib.sha256(raw.encode()).hexdigest(),
                        "platformFile": PLATFORM_FILES[source],
                        "publishedSha256": hashlib.sha256(published).hexdigest()}
    runtime_rows = {}
    for source in ("schemas.py", "asset_frames.py", "road_material_binding.py", "authoring_run_contract.py", "authoring_run_contract_v2.py", "official_scene_contract.py"):
        target = FILES[source]
        published = runtime_payloads[source]
        destination = ROOT / "modules/simulation/services/simulation-service/application/runtime" / target
        if check:
            if not destination.is_file() or destination.read_bytes() != published:
                raise ValueError(f"运行时契约发布快照过期：{target}")
        else:
            destination.write_bytes(published)
        runtime_rows[source] = {"runtimeFile": target, "publishedSha256": hashlib.sha256(published).hexdigest()}
    manifest = {"contract": "aw-hil.scene-document/1", "owner": "modules/scene-editor/services/scene-editor-service/api/app",
                "files": rows, "runtimeFiles": runtime_rows}
    path = MODULE / "contracts/platform-v1.manifest.json"
    content = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
    if check:
        if not path.is_file() or path.read_bytes() != content:
            raise ValueError("契约发布清单过期")
    else:
        path.write_bytes(content)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    publish_native_map(args.check)
    print(json.dumps(publish(args.check), ensure_ascii=False, indent=2))
