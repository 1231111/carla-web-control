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
ROOT = MODULE.parents[1]
FILES = {
    "schemas.py": "authoring_schema_v1.py",
    "documents.py": "authoring_document_v1.py",
    "asset_frames.py": "actor_asset_frames.py",
    "road_material_binding.py": "authoring_road_material_binding.py",
    "authoring_run_contract.py": "authoring_run_contract_v1.py",
    "authoring_run_contract_v2.py": "authoring_run_contract_v2.py",
}
BANNER = "# Published aw-hil.scene-document/1 contract. DO NOT EDIT; use tools/publish-contract.py.\n"
V2_BANNER = "# Published aw-hil.authoring-plan/2 contract. DO NOT EDIT; use tools/publish-contract.py.\n"


def publish(check=False):
    rows = {}
    for source, target in FILES.items():
        raw = (MODULE / "api/app" / source).read_text(encoding="utf-8")
        body = raw.replace("from .schemas import ", "from .authoring_schema_v1 import ").replace("from .asset_frames import ", "from .actor_asset_frames import ")
        if source == "authoring_run_contract_v2.py":
            body = body.replace("from .authoring_run_contract import ", "from .authoring_run_contract_v1 import ")
        banner = V2_BANNER if source == "authoring_run_contract_v2.py" else BANNER
        published = (banner + body).encode("utf-8")
        destination = ROOT / "services/platform-api/app" / target
        if check:
            if not destination.is_file() or destination.read_bytes() != published:
                raise ValueError(f"契约发布快照过期：{target}")
        else:
            destination.write_bytes(published)
        rows[source] = {"sourceSha256": hashlib.sha256(raw.encode()).hexdigest(),
                        "platformFile": target,
                        "publishedSha256": hashlib.sha256(published).hexdigest()}
    runtime_rows = {}
    for source in ("schemas.py", "asset_frames.py", "road_material_binding.py", "authoring_run_contract.py", "authoring_run_contract_v2.py"):
        target = FILES[source]
        published = (ROOT / "services/platform-api/app" / target).read_bytes()
        destination = ROOT / "services/simulation-service/application/runtime" / target
        if check:
            if not destination.is_file() or destination.read_bytes() != published:
                raise ValueError(f"运行时契约发布快照过期：{target}")
        else:
            destination.write_bytes(published)
        runtime_rows[source] = {"runtimeFile": target, "publishedSha256": hashlib.sha256(published).hexdigest()}
    manifest = {"contract": "aw-hil.scene-document/1", "owner": "modules/scene-editor/api/app",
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
    print(json.dumps(publish(parser.parse_args().check), ensure_ascii=False, indent=2))
