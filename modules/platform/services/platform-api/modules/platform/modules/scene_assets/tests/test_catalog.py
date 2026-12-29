"""Characterize read-only identity, authority and exact-version boundaries."""
from copy import deepcopy
import asyncio
import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from modules.platform.modules.scene_assets.api.router import build_catalog_router
from modules.platform.modules.scene_assets.application.catalog import SceneAssetCatalog
from modules.platform.modules.scenarios.api.catalog_port import ScenarioReadPort, OfficialSceneReadPort
from modules.platform.modules.resource_library.api.catalog_port import ResourceReadPort, ActorAssetReadPort


def scenario_port():
    records = {"old": {"id": "old", "scenarioId": "same", "version": "v1", "snapshot": {"value": 1}},
               "new": {"id": "new", "scenarioId": "same", "version": "v2", "snapshot": {"value": 2}}}

    async def listing(**kwargs):
        assert kwargs["projectId"] is None and kwargs["status"] is None
        return {"data": {"scenarios": [{"id": "same", "name": "场景", "currentVersionId": "new", "status": "active"}], "total": 1}}

    async def versions(identity, **kwargs):
        return {"data": {"versions": list(records.values())}}

    async def exact(identity, version):
        if version not in records:
            raise FileNotFoundError(version)
        return {"data": records[version]}
    return ScenarioReadPort(listing, versions, exact), records


def resource_port():
    record = {"id": "same", "name": "车辆档案", "type": "vehicle", "version": 2,
              "config": {"mass": 2}, "history": [{"version": 1, "config": {"mass": 1}, "updatedAt": "before"}],
              "capabilities": ["current-only"], "status": "active"}
    asset = {"id": "actor-resource", "type": "actor-asset", "version": 1, "config": {"kind": "vehicle"}}

    async def listing(**kwargs):
        assert kwargs["type"] is None
        return {"data": {"resources": [record, asset]}}

    async def exact(identity):
        if identity != record["id"]:
            raise FileNotFoundError(identity)
        return {"data": record}
    return ResourceReadPort(listing, exact), record


def api_for(providers, principal):
    app = FastAPI()
    app.include_router(build_catalog_router(SceneAssetCatalog(providers), principal))
    return TestClient(app)


def test_shared_ids_keep_sources_exact_versions_and_do_not_grant_engine_approval():
    scenes, originals = scenario_port()
    resources, resource = resource_port()
    client = api_for({"scenario": scenes, "resource": resources}, lambda request: {"id": "viewer", "role": "viewer"})
    before = deepcopy((originals, resource))
    response = client.get("/api/v1/scene-assets/catalog")
    assert response.status_code == 200
    value = response.json()["data"]
    assert value["contractVersion"] == "aw-hil.scene-assets-catalog/1"
    assert [(r["source"], r["id"]) for r in value["items"]] == [("resource", "same"), ("scenario", "same")]
    assert all(r["engineVerified"] is False and r["productionAccepted"] is False for r in value["items"])
    assert all(r["readiness"]["ready"] is False for r in value["items"])
    assert next(r for r in value["items"] if r["source"] == "scenario")["versions"] == ["old", "new"]
    resolved = client.get("/api/v1/scene-assets/resolve", params={"source": "scenario", "id": "same", "version": "old"})
    assert resolved.json()["data"]["record"]["snapshot"] == {"value": 1}
    assert client.get("/api/v1/scene-assets/resolve", params={"source": "scenario", "id": "same", "version": "missing"}).status_code == 404
    assert client.get("/api/v1/scene-assets/resolve", params={"source": "scenario", "id": "same"}).status_code == 422
    assert (originals, resource) == before


def test_resource_history_is_exact_and_excludes_current_capabilities_and_actor_projection():
    port, original = resource_port()
    rows = asyncio.run(port.list({"id": "viewer", "role": "viewer"}))
    assert len(rows) == 1 and rows[0]["versions"] == [1, 2]
    result = asyncio.run(port.get({}, "same", "1"))
    assert result["config"] == {"mass": 1} and result["version"] == 1
    assert "capabilities" not in result
    result["config"]["mass"] = 99
    assert original["history"][0]["config"]["mass"] == 1


def test_authentication_precedes_all_provider_reads_and_write_routes_do_not_exist():
    class Forbidden:
        async def list(self, actor):
            raise AssertionError("anonymous provider access")
        async def get(self, actor, identity, version):
            raise AssertionError("anonymous provider access")
    client = api_for({"scenario": Forbidden()}, lambda request: None)
    assert client.get("/api/v1/scene-assets/catalog").status_code == 401
    assert client.get("/api/v1/scene-assets/resolve?source=scenario&id=s&version=v").status_code == 401
    assert client.post("/api/v1/scene-assets/catalog", json={}).status_code == 405


def test_catalog_paginates_after_source_kind_filter_and_does_not_hide_provider_failure():
    scenes, _ = scenario_port()
    resources, _ = resource_port()
    client = api_for({"scenario": scenes, "resource": resources}, lambda request: {"id": "viewer", "role": "viewer"})
    data = client.get("/api/v1/scene-assets/catalog?kind=scene&limit=1").json()["data"]
    assert data["total"] == 1 and data["items"][0]["source"] == "scenario" and data["hasMore"] is False
    assert client.get("/api/v1/scene-assets/catalog?source=unknown").status_code == 422
    assert client.get("/api/v1/scene-assets/catalog?limit=201").status_code == 422
    assert client.get("/api/v1/scene-assets/catalog?source=scenario&source=resource").status_code == 422

    class Unavailable:
        async def list(self, actor):
            raise OSError("unavailable")
    failed = api_for({"scenario": scenes, "resource": Unavailable()}, lambda request: {"id": "viewer", "role": "viewer"})
    assert failed.get("/api/v1/scene-assets/catalog").status_code == 503


def test_official_owner_is_checked_by_existing_store_before_returning_record(tmp_path):
    class ExistingStore:
        def list(self, actor):
            return [] if actor["id"] != "owner" else [{"id": "official", "versionId": "v1", "name": "原生"}]
        def get(self, identity, version, actor):
            if actor["id"] != "owner":
                raise PermissionError("owner only")
            return {"scenarioId": identity, "versionId": version, "ownerId": "owner", "plan": {"x": 1}}
    port = OfficialSceneReadPort(ExistingStore().list, ExistingStore().get)
    client = api_for({"official-scene": port}, lambda request: {"id": "other", "role": "operator"})
    assert client.get("/api/v1/scene-assets/catalog").json()["data"]["items"] == []
    assert client.get("/api/v1/scene-assets/resolve?source=official-scene&id=official&version=v1").status_code == 403
    assert list(tmp_path.iterdir()) == []


def test_actor_asset_uses_public_exact_record_and_returns_detached_data():
    raw = {"assetId": "asset", "version": 2, "history": [{"version": 1}],
           "name": "模型", "config": {"kind": "vehicle"}, "status": "active"}
    def exact(identity, version):
        assert identity == "asset" and version == 1
        return {**raw, "version": version}
    def public(row):
        return {"assetId": row["assetId"], "version": row["version"], "kind": "vehicle",
                "engineAssetBinding": None, "formalReviewReady": False}
    port = ActorAssetReadPort(lambda: [raw], exact, public)
    client = api_for({"actor-asset": port}, lambda request: {"id": "viewer", "role": "viewer"})
    listed = client.get("/api/v1/scene-assets/catalog").json()["data"]
    assert listed["items"][0]["versions"] == [1, 2]
    result = client.get("/api/v1/scene-assets/resolve?source=actor-asset&id=asset&version=1").json()["data"]
    assert result["record"]["version"] == 1 and result["engineVerified"] is False
    assert result["record"]["formalReviewReady"] is False
    assert client.get("/api/v1/scene-assets/resolve?source=actor-asset&id=asset&version=latest").status_code == 422


@pytest.mark.parametrize("role", ["viewer", "operator", "admin"])
def test_read_roles_do_not_change_execution_qualification(role):
    port, _ = scenario_port()
    client = api_for({"scenario": port}, lambda request: {"id": role, "role": role})
    data = client.get("/api/v1/scene-assets/resolve?source=scenario&id=same&version=old").json()["data"]
    assert data["engineVerified"] is False and data["productionAccepted"] is False


def test_composition_uses_published_read_callbacks_without_returning_runtime_or_registry(tmp_path):
    from modules.platform.modules.scene_assets.api.composition import providers_from_runtime
    scenes, _ = scenario_port()
    resources, _ = resource_port()
    runtime = SimpleNamespace(
        list_scenarios=scenes.list_records, list_scenario_versions=scenes.list_versions,
        get_scenario_version=scenes.read_version, list_resources=resources.list_records,
        get_resource=resources.read_record, management_store=SimpleNamespace(base_dir=tmp_path),
        _actor_asset_registry=SimpleNamespace(list=lambda: [], get=lambda *args: {}, public=lambda row: row))
    providers = providers_from_runtime(runtime)
    assert set(providers) == {"scenario", "official-scene", "resource", "actor-asset"}
    assert all(not hasattr(port, "runtime") and not hasattr(port, "registry") for port in providers.values())
    assert not (tmp_path / "exam").exists()


def test_official_real_store_owner_gate_precedes_plan_validation_and_never_creates_missing_root(tmp_path):
    from modules.platform.modules.scenarios.api.official import OfficialScenes
    missing = tmp_path / "absent"
    untouched = OfficialScenes(missing)
    client = api_for({"official-scene": OfficialSceneReadPort(untouched.list, untouched.get)},
                     lambda request: {"id": "other", "role": "viewer"})
    assert client.get("/api/v1/scene-assets/catalog").status_code == 200
    assert not missing.exists()
    original = {"id": "official", "scenarioId": "official", "versionId": "v1", "ownerId": "owner",
                "name": "私有原生场景", "sourceKind": "carla-official", "sha256": "0" * 64,
                "plan": {"deliberately": "invalid-owner-private-plan"}, "productionAccepted": False}
    (tmp_path / "official.json").write_text(json.dumps(original), encoding="utf-8")
    store = OfficialScenes(tmp_path)
    restricted = api_for({"official-scene": OfficialSceneReadPort(store.list, store.get)},
                        lambda request: {"id": "other", "role": "operator"})
    assert restricted.get("/api/v1/scene-assets/catalog").json()["data"]["items"] == []
    response = restricted.get("/api/v1/scene-assets/resolve?source=official-scene&id=official&version=v1")
    assert response.status_code == 403 and "invalid-owner-private-plan" not in response.text
    assert json.loads((tmp_path / "official.json").read_text(encoding="utf-8")) == original


def test_catalog_exact_id_is_source_qualified_and_preserves_version_choices():
    scenes, _ = scenario_port()
    resources, _ = resource_port()
    client = api_for({"scenario": scenes, "resource": resources}, lambda request: {"id": "viewer", "role": "viewer"})
    data = client.get("/api/v1/scene-assets/catalog?source=scenario&id=same").json()["data"]
    assert data["total"] == 1 and data["items"][0]["versions"] == ["old", "new"]
    assert client.get("/api/v1/scene-assets/catalog?id=same").status_code == 422
    assert client.get("/api/v1/scene-assets/catalog?source=scenario&id=absent").json()["data"]["total"] == 0


def test_unknown_role_is_rejected_before_provider_reads():
    class Forbidden:
        async def list(self, actor):
            raise AssertionError("invalid role provider access")
    client = api_for({"scenario": Forbidden()}, lambda request: {"id": "guest", "role": "guest"})
    assert client.get("/api/v1/scene-assets/catalog").status_code == 403


