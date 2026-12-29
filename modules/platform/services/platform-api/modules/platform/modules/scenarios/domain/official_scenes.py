"""Immutable official-native source scenes, distinct from custom GLB delivery."""
from __future__ import annotations
from copy import deepcopy
import json
import os
from pathlib import Path
import threading
import uuid


class OfficialScenes:
    def __init__(self,directory):
        self.root=Path(directory);self.lock=threading.RLock()

    def publish(self,document,source,actor,tested_vehicle_ids=None, *, dynamics=None):
        from ..contracts.official_scene_contract import (
            build_official_scene_plan,build_official_four_vut_plan,build_editor_official_scene_plan,
            official_hash)
        from ..contracts.authoring_schema_v1 import SceneDocument
        scenario_id=str(uuid.uuid4());version_id=str(uuid.uuid4())
        if dynamics is not None:
            canonical = SceneDocument.model_validate(document).model_dump(mode="json",exclude_none=True)
            if tested_vehicle_ids is not None:
                plan=build_official_four_vut_plan(scenario_id,version_id,canonical,source,tested_vehicle_ids,dynamics=dynamics)
            else:
                plan=build_editor_official_scene_plan(scenario_id,version_id,canonical,source,dynamics=dynamics)
        else:
            plan=(build_official_four_vut_plan(scenario_id,version_id,document,source,tested_vehicle_ids) if tested_vehicle_ids is not None
                  else build_official_scene_plan(scenario_id,version_id,document,source))
        record={"id":scenario_id,"scenarioId":scenario_id,"versionId":version_id,"ownerId":actor["id"],"name":plan["document"]["name"],
                "sourceKind":"carla-official","plan":plan,"sha256":official_hash(plan),"productionAccepted":False}
        raw=json.dumps(record,sort_keys=True,separators=(",",":"),allow_nan=False,ensure_ascii=False).encode()
        with self.lock:
            self.root.mkdir(parents=True,exist_ok=True)
            path=self.root/(scenario_id+".json");pending=self.root/(scenario_id+".pending")
            try:
                with pending.open("xb") as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
                os.link(pending,path)
            finally:pending.unlink(missing_ok=True)
        return deepcopy(record)

    def get(self,scenario_id,version_id,actor):
        from cluster_runtime.exam_contracts import identifier
        from ..contracts.official_scene_contract import validate_official_scene_plan,official_hash
        identifier(scenario_id);identifier(version_id)
        record=json.loads((self.root/(scenario_id+".json")).read_bytes())
        if record["versionId"]!=version_id:raise FileNotFoundError("official version not found")
        if actor["role"]!="admin" and actor["id"]!=record["ownerId"]:raise PermissionError("官方场景属于其他用户")
        validate_official_scene_plan(record["plan"])
        if official_hash(record["plan"])!=record["sha256"]:raise ValueError("官方场景版本摘要不符")
        return record

    def list(self,actor):
        return [{k:r[k] for k in ("id","versionId","name","sourceKind","sha256")} for p in sorted(self.root.glob("*.json"))
                if (r:=json.loads(p.read_bytes()))["ownerId"]==actor["id"] or actor["role"]=="admin"]

    def referenced_dynamics_versions(self,resource_id):
        """Server-side dependency scan; immutable official versions pin profiles.

        An unreadable or corrupt record aborts the scan so callers cannot
        silently discard a profile version whose dependency is uncertain.
        """
        from ..contracts.official_scene_contract import validate_official_scene_plan,official_hash
        references=[]
        with self.lock:
            for path in sorted(self.root.glob("*.json")):
                record=json.loads(path.read_bytes())
                plan=validate_official_scene_plan(record["plan"])
                if official_hash(plan)!=record["sha256"]:
                    raise ValueError("官方场景版本摘要不符，禁止清理动力学历史")
                versions={row["resourceVersion"] for row in plan.get("dynamics",[])
                          if row["resourceId"]==resource_id}
                references.extend({"type":"official-scene-version","id":record["versionId"],
                    "scenarioId":record["scenarioId"],"name":record["name"],"resourceVersion":version}
                    for version in sorted(versions))
        return references
