"""Pure frozen-profile fixtures; no CARLA, services or business files are used."""
from copy import deepcopy
from hashlib import sha256
import json

import pytest

from app import official_scene_contract as contract
from app.schemas import SceneDocument


def source_fixture():
    blueprints = [{"id": "vehicle.tesla.model3", "tags": ["vehicle"], "attributes": []}]
    return {"schemaVersion": contract.SOURCE_SCHEMA, "serverVersion": "1.0", "worldId": "123",
        "mapName": "Town10HD_Opt", "opendriveSha256": "a" * 64,
        "blueprints": blueprints, "blueprintsSha256": contract.official_hash(blueprints),
        "mapActors": [], "spawnPoints": [],
        "weather": {key: 0. for key in contract.WEATHER_REQUIRED}}


def scene_fixture(*, bound=True):
    source = source_fixture()
    asset = contract.native_asset_catalog(source)["assets"][0]
    actor = {key: asset[key] for key in ("assetId", "assetVersion", "assetDigest", "blueprintId", "kind")}
    actor.update(id="ego", role="ego", name="原生主车", pose={"x": 0., "y": 0., "z": .7, "yawDeg": 0.},
                 speedMps=0., route=[])
    if bound:
        actor["dynamicsProfile"] = {"resourceId": "frozen-profile", "resourceVersion": 2, "resourceType": "vehicle"}
    npc = {**deepcopy(actor), "id": "npc", "role": "traffic", "name": "保留默认前车"}
    npc["pose"]["x"] = 20.
    npc.pop("dynamicsProfile", None)
    document = SceneDocument.model_validate({"schemaVersion": "aw-hil.scene-document/1", "name": "动力学合同测试",
        "durationS": 2., "road": {"source": "carla-map", "mapName": source["mapName"], "roadMu": .8},
        "actors": [actor, npc], "environment": {"weather": "clear", "nativeWeather": {
            "source": "native-readback", "targetCarlaVersion": "1.0", "parameters": source["weather"]}},
        "provenance": {"source": contract.EDITOR_SOURCE, "sourceSha256": contract.official_hash(source)}}
        ).model_dump(mode="json", exclude_none=True)
    config = {"model": "tesla-model3", "nativePhysics": {"schemaVersion": "aw-hil.native-dynamics/2",
        "blueprintId": "vehicle.tesla.model3", "targetCarlaVersion": "1.0",
        "source": "显式软件夹具，非实车标定", "params": {"massKg": 1900.}}}
    return document, source, [profile_row(config)]


def profile_row(config):
    digest = sha256(json.dumps(config, sort_keys=True, ensure_ascii=True, allow_nan=False,
                              separators=(",", ":")).encode("utf8")).hexdigest()
    return {"resourceId": "frozen-profile", "resourceVersion": 2, "configSha256": digest, "config": config}


def build(document, source, dynamics):
    return contract.build_editor_official_scene_plan("editor-scene", "published-version", document, source,
                                                     dynamics=dynamics)


def test_bound_native_document_can_be_saved_without_granting_runtime_qualification():
    document, source, _ = scene_fixture()
    classified = contract.validate_native_editor_document(document, source, require_all_native=True)
    assert classified["nativeActors"] == document["actors"]
    assert contract.validate_native_editor_document(document)["nativeActors"] == document["actors"]


def test_v2_closes_exact_profile_without_changing_published_document_or_native_manifest():
    document, source, dynamics = scene_fixture()
    before = deepcopy((document, source, dynamics))
    plan = build(document, source, dynamics)
    assert plan["schemaVersion"] == "aw-hil.official-scene-plan/2"
    assert contract.DYNAMICS_PLAN_SCHEMA in contract.OFFICIAL_PLAN_SCHEMAS
    assert plan["document"] == document and plan["documentSha256"] == contract.official_hash(document)
    assert plan["dynamics"] == dynamics
    assert plan["actors"] == [contract.official_actor_manifest(actor, source) for actor in document["actors"]]
    assert contract.validate_official_scene_plan(plan) == plan
    assert (document, source, dynamics) == before
    plan["dynamics"][0]["config"]["nativePhysics"]["params"]["massKg"] = 1.
    assert dynamics[0]["config"]["nativePhysics"]["params"]["massKg"] == 1900.


def test_v1_default_plan_shape_and_digest_remain_unchanged():
    document, source, _ = scene_fixture(bound=False)
    plan = contract.build_editor_official_scene_plan("editor-scene", "published-version", document, source)
    assert plan["schemaVersion"] == contract.PLAN_SCHEMA
    assert set(plan) == {"schemaVersion", "scenarioId", "scenarioVersionId", "document", "documentSha256",
                         "nativeSource", "actors", "productionAccepted"}
    assert contract.official_hash(plan) == "4d724b7d9c1014500917850bc9d755ed654d803754a63e46b27ea0ab13cfc830"


def test_legacy_builders_and_legacy_versions_do_not_accept_bound_profiles():
    document, source, dynamics = scene_fixture()
    with pytest.raises(ValueError):
        contract.build_official_scene_plan("editor-scene", "published-version", document, source)
    plan = build(document, source, dynamics)
    for schema in (contract.PLAN_SCHEMA, contract.FOUR_PLAN_SCHEMA, "aw-hil.official-scene-plan/999"):
        damaged = deepcopy(plan)
        damaged["schemaVersion"] = schema
        with pytest.raises(ValueError):
            contract.validate_official_scene_plan(damaged)


def test_existing_four_vehicle_default_plan_keeps_its_independent_version():
    document, source, _ = scene_fixture(bound=False)
    for index in (2, 3):
        actor = {**deepcopy(document["actors"][1]), "id": "npc" + str(index)}
        actor["pose"]["x"] = 20. * index
        document["actors"].append(actor)
    ids = [actor["id"] for actor in document["actors"]]
    plan = contract.build_official_four_vut_plan("editor-scene", "published-version", document, source, ids)
    assert plan["schemaVersion"] == contract.FOUR_PLAN_SCHEMA and plan["testedVehicleIds"] == ids
    assert "dynamics" not in plan
    assert contract.validate_official_four_vut_plan(plan) == plan


@pytest.mark.parametrize("directory", [None, [], [{"resourceId": "missing-fields"}]])
def test_profile_reference_cannot_run_without_complete_frozen_directory(directory):
    document, source, _ = scene_fixture()
    with pytest.raises(ValueError):
        build(document, source, directory)


def test_unbound_scene_rejects_extra_profiles_and_retains_v1_for_empty_directory():
    document, source, dynamics = scene_fixture(bound=False)
    with pytest.raises(ValueError):
        build(document, source, dynamics)
    assert build(document, source, [])["schemaVersion"] == contract.PLAN_SCHEMA


@pytest.mark.parametrize("damage", [
    lambda plan: plan.update(unexpected=True),
    lambda plan: plan["dynamics"].append(deepcopy(plan["dynamics"][0])),
    lambda plan: plan["dynamics"][0].update(resourceVersion=True),
    lambda plan: plan["dynamics"][0].update(resourceId="wrong-profile"),
    lambda plan: plan["dynamics"][0].update(configSha256="b" * 64),
    lambda plan: plan["dynamics"][0].update(extra=True),
    lambda plan: plan["dynamics"][0].update(config=[]),
    lambda plan: plan.update(dynamics=[]),
    lambda plan: plan.update(dynamics={}),
])
def test_v2_rejects_broken_profile_identity_and_directory(damage):
    document, source, dynamics = scene_fixture()
    plan = build(document, source, dynamics)
    damage(plan)
    with pytest.raises(ValueError):
        contract.validate_official_scene_plan(plan)


@pytest.mark.parametrize("damage", [
    lambda config: config.update(extra=True),
    lambda config: config.update(model="nissan-patrol"),
    lambda config: config["nativePhysics"].update(blueprintId="vehicle.nissan.patrol"),
    lambda config: config["nativePhysics"].update(targetCarlaVersion="0.9.16"),
    lambda config: config["nativePhysics"].update(targetCarlaVersion=None),
    lambda config: config["nativePhysics"].update(schemaVersion="unsupported"),
    lambda config: config["nativePhysics"].update(schemaVersion=[]),
    lambda config: config["nativePhysics"].update(source=""),
    lambda config: config["nativePhysics"].update(params={}),
    lambda config: config["nativePhysics"].update(params={"massKg": float("nan")}),
    lambda config: config["nativePhysics"].update(params={1: 2}),
])
def test_v2_rejects_invalid_profile_envelope_even_when_rehashed(damage):
    document, source, dynamics = scene_fixture()
    config = deepcopy(dynamics[0]["config"])
    damage(config)
    try:
        row = profile_row(config)
    except ValueError:
        row = {**dynamics[0], "config": config}
    with pytest.raises(ValueError):
        build(document, source, [row])


def test_existing_mass_profile_and_omitted_target_remain_supported():
    document, source, _ = scene_fixture()
    config = {"model": "tesla-model3", "nativePhysics": {"schemaVersion": "aw-hil.native-mass/1",
        "blueprintId": "vehicle.tesla.model3", "source": "旧质量档案夹具", "massKg": 1900.}}
    plan = build(document, source, [profile_row(config)])
    assert contract.validate_official_scene_plan(plan) == plan


def test_unreferenced_directory_row_is_rejected_even_with_another_valid_binding():
    document, source, dynamics = scene_fixture()
    extra = {**deepcopy(dynamics[0]), "resourceId": "unreferenced-profile"}
    with pytest.raises(ValueError):
        build(document, source, [*dynamics, extra])


def test_nonvehicle_dynamics_reference_is_rejected_before_qualification():
    document, source, _ = scene_fixture()
    document["actors"][0]["kind"] = "obstacle"
    with pytest.raises(ValueError):
        contract.validate_native_editor_document(document, source)


def test_same_exact_profile_may_be_shared_without_duplicate_directory_rows():
    document, source, dynamics = scene_fixture()
    document["actors"][1]["dynamicsProfile"] = deepcopy(document["actors"][0]["dynamicsProfile"])
    plan = build(document, source, dynamics)
    assert len(plan["dynamics"]) == 1


def test_v2_requires_editor_provenance_and_at_least_one_bound_vehicle():
    document, source, dynamics = scene_fixture()
    plan = build(document, source, dynamics)
    for mutate in (lambda doc: doc["provenance"].update(source="unrelated"),
                   lambda doc: doc["actors"][0].pop("dynamicsProfile")):
        damaged = deepcopy(plan)
        mutate(damaged["document"])
        damaged["documentSha256"] = contract.official_hash(damaged["document"])
        with pytest.raises(ValueError):
            contract.validate_official_scene_plan(damaged)
