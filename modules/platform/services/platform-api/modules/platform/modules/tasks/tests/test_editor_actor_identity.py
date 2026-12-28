"""UUID actor identities from editor roles survive private-store task closure."""
from copy import deepcopy

from modules.platform.modules.tasks.tests.test_editor_native_execution import (
    app_fixture, document_fixture, save_publish, task_body, HEADERS)
from modules.platform.modules.scenarios.contracts.authoring_schema_v1 import SceneDocument

EGO = "actor-e63415dd-2e35-4047-8819-84c5160c3373"
NPC = "actor-9ac5caca-4f2b-49b9-87aa-1fd9ff3ac10a"


def test_editor_role_freezes_real_actor_ids_without_rewriting_published_document(tmp_path):
    client,runtime,store,_=app_fixture(tmp_path)
    raw=document_fixture();mapping={"ego":EGO,"npc":NPC}
    for actor in raw["actors"]:actor["id"]=mapping[actor["id"]]
    for event in raw["script"]["events"]:event["actorId"]=mapping[event["actorId"]]
    for rule in raw["script"]["evaluations"]:rule["actorId"]=mapping[rule["actorId"]]
    document=SceneDocument.model_validate(raw).model_dump(mode="json",exclude_none=True)
    saved,version=save_publish(client,document)
    frozen_document=deepcopy(version["snapshot"]["metadata"]["authoringDocument"])
    response=client.post("/api/v1/exam/tasks",json=task_body(saved["id"],version["id"]),headers=HEADERS)
    assert response.status_code==200,response.text
    task=response.json()["data"];plan=task["frozen"]
    assert [a["id"] for a in plan["scenario"]["actors"]]==[EGO,NPC]
    assert plan["scenario"]["authoringPlan"]["document"]==document
    assert plan["scenario"]["authoringPlan"]["documentSha256"]==frozen_document["sha256"]
    assert plan["safetyObservation"]["geometry"]["expectedPairs"]==[
        {"sourceId":f"geometry:{EGO}:{NPC}","egoActorId":EGO,"participantActorId":NPC}]
    assert [r["participantId"] for r in plan["safetyObservation"]["roster"]]==[EGO,NPC]
    assert {r["sourceId"] for r in plan["safetyObservation"]["expectedSources"]}=={
        f"collision:{EGO}",f"collision:{NPC}","script-trigger:npc-brake"}
    assert plan["scenario"]["script"]["events"][0]["actorId"]==NPC
    response=client.post(f"/api/v1/exam/tasks/{task['id']}/start",json={},headers=HEADERS)
    assert response.status_code==200,response.text
    assert runtime.gateway_client.exam_request.call_args.args[3]==plan
    assert runtime.scenario_versions[saved["id"]][-1]["snapshot"]["metadata"]["authoringDocument"]==frozen_document
