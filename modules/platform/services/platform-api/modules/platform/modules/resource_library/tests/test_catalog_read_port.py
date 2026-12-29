"""Owner integration: the public read port never mutates or approves an asset."""
import asyncio
from copy import deepcopy
import hashlib

from ..api.catalog_port import ActorAssetReadPort
from ..domain.actor_assets import ActorAssetRegistry
from ..infrastructure.actor_asset_files import ActorAssetFileStore
from .test_actor_assets import asset, glb


def test_real_actor_registry_preserves_unverified_qualification_and_file_bytes(tmp_path):
    files = ActorAssetFileStore(tmp_path / "files")
    resources = {}
    registry = ActorAssetRegistry(resources, lambda *_: None, lambda *_: [], files)
    original = glb()
    digest = hashlib.sha256(original).hexdigest()
    registry.create(asset(digest), original)
    before = deepcopy(resources)
    port = ActorAssetReadPort(registry.list, registry.get, registry.public)
    actor = {"id": "viewer", "role": "viewer"}
    summary = asyncio.run(port.list(actor))
    assert summary[0]["id"] == "test-car" and summary[0]["versions"] == [1]
    record = asyncio.run(port.get(actor, "test-car", "1"))
    assert record["source"]["sha256"] == digest
    assert record["formalReviewReady"] is False and "engineAssetBinding" not in record
    assert resources == before and files.read(digest) == original
