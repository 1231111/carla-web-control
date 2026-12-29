"""Redis-session protected user facade; the host only assembles public ports."""
from __future__ import annotations

import json
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from cluster_runtime.transport import Endpoint
from ..domain.exam_tasks import ExamTasks, verify_archive, validate_exam_seed, validate_event_grace_frames
from .exam_http import configuration_body


OFFICIAL_DOCUMENT_BYTES = 4 * 1024 * 1024
OFFICIAL_PUBLISH_BYTES = OFFICIAL_DOCUMENT_BYTES + 64 * 1024


def build_exam_router(runtime, *, store=None, algorithm_endpoint=None, archive_endpoint=None):
    router=APIRouter(prefix="/api/v1/exam",tags=["AI考试"])
    store=store or ExamTasks(Path(runtime.management_store.base_dir)/"exam")
    from modules.platform.modules.scenarios.api.official import OfficialScenes, current_native_source
    from modules.platform.modules.scenarios.contracts.official_scene_contract import is_native_editor_document, validate_native_editor_document
    official_scenes=OfficialScenes(store.root/"official-scenes")

    async def authorize(request, write=False):
        actor=await run_in_threadpool(runtime.principal_from_request,request,runtime.users)
        if actor is None: raise HTTPException(401,"请先登录")
        if write and actor.get("role") not in {"admin","operator"}: raise HTTPException(403,"当前账户没有考试操作权限")
        return actor

    body=configuration_body

    async def call(callback,*args):
        try: return await run_in_threadpool(callback,*args)
        except PermissionError as exc: raise HTTPException(403,str(exc)) from None
        except FileNotFoundError: raise HTTPException(404,"记录不存在") from None
        except FileExistsError as exc: raise HTTPException(409,str(exc)) from None
        except (ValueError,KeyError) as exc: raise HTTPException(422,str(exc)) from None
        except (ConnectionError,OSError) as exc: raise HTTPException(503,"独立服务未就绪: "+str(exc)) from None

    async def algorithm(method,path,payload=None):
        def perform():
            port=algorithm_endpoint or Endpoint.from_env("AW_HIL_EXAM_ALGORITHM")
            try:return port.json(method,"/internal/v1/exam"+path,payload,timeout=30,max_bytes=4*1024*1024)
            finally:
                if algorithm_endpoint is None:port.close()
        return await call(perform)

    async def archive(run_id):
        def perform():
            from ..domain.exam_archive_reader import read_archive
            port=archive_endpoint or Endpoint.from_env("AW_HIL_EXAM_ARCHIVE_READ")
            try:return verify_archive(read_archive(port,run_id))
            finally:
                if archive_endpoint is None:port.close()
        return await call(perform)

    async def run_record(run_id,actor):
        return await call(store.get,run_id,actor,"runs")

    def reject_custom_native_alias(document):
        # Reading a historical sealed plan does not authorize a new execution
        # under an identity already owned by the custom asset registry.
        registered=runtime._actor_asset_registry.registered_asset_ids()
        if any(row.get("assetId") in registered for row in document.get("actors",[])):
            raise ValueError("native_asset_collision：官方场景引用了已登记自制资产编号；保留历史只读，禁止冒充该资产新冻结或启动正式Run")

    def native_dynamics_directory(document):
        from modules.platform.modules.resource_library.api.ports import actor_assets
        rows={}
        for participant in document.get("actors",[]):
            reference=participant.get("dynamicsProfile")
            if reference is None:continue
            try:
                row=actor_assets.freeze_vehicle_dynamics(runtime._actor_asset_registry.resources,reference,participant["blueprintId"])
            except (actor_assets.AssetError,ValueError) as exc:
                raise ValueError("native_dynamics_invalid："+str(exc)) from exc
            rows[(row["resourceId"],row["resourceVersion"])]=row
        return list(rows.values())

    def verify_official_dynamics(plan,source):
        # Historical GET remains self-contained; a new execution must verify
        # the same live source and authoritative exact profiles again.
        if "dynamics" not in plan:return
        from modules.platform.modules.scenarios.contracts.official_scene_contract import (
            build_editor_official_scene_plan,build_official_four_vut_plan,FOUR_PLAN_SCHEMAS)
        settings={"custom_asset_ids":runtime._actor_asset_registry.registered_asset_ids(),
                  "dynamics":native_dynamics_directory(plan["document"])}
        if plan["schemaVersion"] in FOUR_PLAN_SCHEMAS:
            current=build_official_four_vut_plan(plan["scenarioId"],plan["scenarioVersionId"],plan["document"],source,
                plan["testedVehicleIds"],**settings)
        else:
            current=build_editor_official_scene_plan(plan["scenarioId"],plan["scenarioVersionId"],plan["document"],source,**settings)
        if current!=plan:raise ValueError("native_dynamics_version_changed：官方场景精确动力学版本与已发布内容不同，禁止执行")

    def resolve_scene(scenario_id, version_id, actor, native_source=None):
        """Use the sole published scene store; never substitute official assets."""
        from modules.platform.modules.tasks.domain.authoring_execution import plan_hash, authoring_blocker
        rows=[r for r in runtime.scenario_versions.get(scenario_id,[]) if r["id"]==version_id]
        if not rows:
            official=official_scenes.get(scenario_id,version_id,actor)
            reject_custom_native_alias(official["plan"]["document"])
            verify_official_dynamics(official["plan"],native_source)
            return {"scenarioId":official["scenarioId"],"versionId":official["versionId"],"sourceKind":"carla-official"},official["plan"]
        if len(rows)!=1:raise ValueError("已发布场景版本不唯一")
        row=rows[0]
        scene={"scenarioId":scenario_id,"versionId":row["id"],"snapshot":row["snapshot"],"snapshotHash":plan_hash(row["snapshot"])}
        try:
            document=((row["snapshot"].get("metadata") or {}).get("authoringDocument") or {}).get("document")
            if is_native_editor_document(document):
                from ..domain.authoring_execution import freeze_native_editor_plan
                scene["sourceKind"]="editor-carla-official"
                closure=freeze_native_editor_plan(scene,runtime._actor_asset_registry,native_source)
            else:
                closure=runtime._freeze_authoring_plan(scene)
            if closure is None:raise ValueError("authoring_document_missing：该版本不是完整制作文档，不能绑定正式考试任务")
        except ValueError as exc:
            issue=authoring_blocker(exc)
            raise SceneBlocked(scene,issue) from exc
        return scene,closure

    async def resolve_current_scene(scenario_id,version_id,actor):
        # Source reads belong at the asynchronous API boundary, never inside the
        # synchronous immutable store or a historical GET of the document.
        rows=[r for r in runtime.scenario_versions.get(scenario_id,[]) if r["id"]==version_id]
        needs_native=any(is_native_editor_document(((row["snapshot"].get("metadata") or {}).get("authoringDocument") or {}).get("document")) for row in rows)
        if not rows:
            official=await call(official_scenes.get,scenario_id,version_id,actor)
            needs_native="dynamics" in official["plan"]
        source=await current_native_source(runtime.gateway_client) if needs_native else None
        return await call(resolve_scene,scenario_id,version_id,actor,source)

    class SceneBlocked(ValueError):
        def __init__(self,scene,issue):
            self.scene,self.issue=scene,issue
            super().__init__(issue["message"]+"；下一步："+issue["nextStep"])

    @router.get("/scenarios/{scenario_id}/versions/{version_id}/preflight")
    async def scene_preflight(scenario_id:str,version_id:str,request:Request):
        actor=await authorize(request)
        from cluster_runtime.exam_contracts import identifier
        from modules.platform.modules.tasks.domain.authoring_execution import plan_hash
        await call(identifier,scenario_id);await call(identifier,version_id)
        try:
            scene,closure=await resolve_current_scene(scenario_id,version_id,actor)
        except HTTPException as error:
            # call() translates validation into the public 422; preserve the
            # actionable blocker for the read-only preflight response.
            if error.status_code!=422:raise
            rows=[r for r in runtime.scenario_versions.get(scenario_id,[]) if r["id"]==version_id]
            if len(rows)!=1:raise
            from ..domain.authoring_execution import authoring_blocker
            document=((rows[0]["snapshot"].get("metadata") or {}).get("authoringDocument") or {}).get("document") or {}
            refs=[{key:row.get(key) for key in ("id","assetId","assetVersion","kind")} for row in document.get("actors",[]) if isinstance(row,dict)]
            return runtime.ok({"contractVersion":"aw-hil.scene-execution-readiness/1","scenarioId":scenario_id,
                "scenarioVersionId":version_id,"sourceKind":"editor-carla-official" if is_native_editor_document(document) else "authored",
                "readyToFreeze":False,"checks":[authoring_blocker(error.detail)],"assetReferences":refs,"productionAccepted":False})
        return runtime.ok({"contractVersion":"aw-hil.scene-execution-readiness/1","scenarioId":scenario_id,
            "scenarioVersionId":version_id,"readyToFreeze":True,"checks":[],
            "sourceKind":scene.get("sourceKind","authored"),"closureSha256":plan_hash(closure),
            "actorCount":len(closure["document"]["actors"]),
            "assetReferences":[{key:row.get(key) for key in ("id","assetId","assetVersion","kind")} for row in closure["document"]["actors"]],
            "productionAccepted":False})

    @router.get("/input-catalog")
    async def catalog(request:Request):
        await authorize(request)
        return runtime.ok(await algorithm("GET","/input-catalog"))

    @router.get("/metric-catalog")
    async def metrics(request:Request):
        await authorize(request)
        from modules.platform.modules.evaluation.api.exam import metric_catalog
        return runtime.ok({"metrics":metric_catalog(),"productionAccepted":False})

    @router.get("/native-source")
    async def native_source(request:Request):
        await authorize(request)
        return runtime.ok(await current_native_source(runtime.gateway_client))

    @router.get("/official-scenes")
    async def official_list(request:Request):
        actor=await authorize(request)
        return runtime.ok({"scenarios":await call(official_scenes.list,actor)})

    @router.get("/official-scenes/{scenario_id}/versions/{version_id}")
    async def official_get(scenario_id:str,version_id:str,request:Request):
        actor=await authorize(request)
        return runtime.ok(await call(official_scenes.get,scenario_id,version_id,actor))

    @router.post("/official-scenes")
    async def official_publish(request:Request):
        actor=await authorize(request,True); value=await body(request,limit=OFFICIAL_PUBLISH_BYTES)
        if "document" not in value or set(value)-{"document","testedVehicleIds"}:raise HTTPException(422,"仅接受制作场景文档与四车编号，原生资产来源由平台读取")
        if type(value["document"]) is not dict:raise HTTPException(422,"场景文档必须是对象")
        document_bytes=json.dumps(value["document"],sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode("utf8")
        if len(document_bytes)>OFFICIAL_DOCUMENT_BYTES:raise HTTPException(413,"场景文档发布内容不能超过4 MiB")
        def validate_public_refs():
            return validate_native_editor_document(value["document"],
                custom_asset_ids=runtime._actor_asset_registry.registered_asset_ids(),require_all_native=True,require_canonical=False)
        await call(validate_public_refs)
        source=await current_native_source(runtime.gateway_client)
        def strict_publish():
            validate_native_editor_document(value["document"],source,
                custom_asset_ids=runtime._actor_asset_registry.registered_asset_ids(),require_all_native=True,require_canonical=False)
            if any(row.get("dynamicsProfile") is not None for row in value["document"].get("actors",[])):
                return official_scenes.publish(value["document"],source,actor,value.get("testedVehicleIds"),
                    dynamics=native_dynamics_directory(value["document"]))
            return official_scenes.publish(value["document"],source,actor,value.get("testedVehicleIds"))
        return runtime.ok(await call(strict_publish))

    @router.get("/algorithms")
    async def algorithms(request:Request):
        await authorize(request)
        return runtime.ok(await algorithm("GET","/algorithms"))

    @router.post("/algorithms")
    async def register(request:Request):
        actor=await authorize(request,True)
        if actor["role"]!="admin": raise HTTPException(403,"进程和远程地址由管理员登记，操作员可选择已登记版本")
        return runtime.ok(await algorithm("POST","/algorithms",await body(request)))

    @router.post("/algorithms/{identity}/check")
    async def check(identity:str,request:Request):
        await authorize(request,True)
        from cluster_runtime.exam_contracts import identifier
        await call(identifier,identity)
        return runtime.ok(await algorithm("POST",f"/algorithms/{identity}/check",{}))

    @router.get("/tasks")
    async def tasks(request:Request):
        actor=await authorize(request)
        return runtime.ok({"tasks":await call(store.list,actor)})

    @router.post("/tasks")
    async def freeze(request:Request):
        actor=await authorize(request,True); config=await body(request)
        await call(validate_exam_seed,config.get("seed"))
        await call(validate_event_grace_frames,config.get("eventGraceFrames",2))
        from cluster_runtime.exam_contracts import identifier
        for key in ("scenarioId","scenarioVersionId"):
            await call(identifier,config.get(key))
        identities=config.get("algorithmIds")
        if type(identities) is not list or not 1<=len(identities)<=8 or any(type(value) is not str for value in identities) or len(set(identities))!=len(identities):
            raise HTTPException(422,"请选择互不重复的被测对象编号，最多八个")
        for identity in identities: await call(identifier,identity)
        supports=config.get("supportAlgorithmIds",[])
        if type(supports) is not list or len(supports)>8 or any(type(value)is not str for value in supports):raise HTTPException(422,"输入上游须为有界对象编号列表")
        for identity in supports:await call(identifier,identity)
        scene,closure=await resolve_current_scene(config["scenarioId"],config["scenarioVersionId"],actor)
        configs=[await algorithm("GET","/algorithms/"+str(identity)) for identity in supports+identities]
        if scene.get("sourceKind") in {"carla-official","editor-carla-official"}:
            observed=await current_native_source(runtime.gateway_client)
            if (scene.get("sourceKind")=="editor-carla-official" or "dynamics" in closure) and observed!=closure["nativeSource"]:
                raise HTTPException(409,"native_source_changed：场景闭包读取后原生来源已变化；未冻结任务")
            source={"worldConnected":True,"map":{"name":observed["mapName"],"opendriveSha256":observed["opendriveSha256"]}}
        else: source=await runtime.gateway_client.preparation_source()
        return runtime.ok(await call(store.freeze,config,actor,scene,closure,configs,source))

    @router.post("/tasks/{task_id}/start")
    async def start(task_id:str,request:Request):
        actor=await authorize(request,True); task=await call(store.get,task_id,actor)
        if task["scene"].get("sourceKind")=="editor-carla-official":
            scene,closure=await resolve_current_scene(task["scenarioId"],task["scenarioVersionId"],actor)
            if scene!=task["scene"] or closure!=task["frozen"]["scenario"]["authoringPlan"]:
                raise HTTPException(409,"native_editor_version_changed：原编辑场景发布版本/资产来源与冻结原文不同，禁止执行")
        elif task["scene"].get("sourceKind")=="carla-official":
            original=await call(official_scenes.get,task["scenarioId"],task["scenarioVersionId"],actor)
            await call(reject_custom_native_alias,original["plan"]["document"])
            if "dynamics" in original["plan"]:
                observed=await current_native_source(runtime.gateway_client)
                await call(verify_official_dynamics,original["plan"],observed)
            if original["plan"]!=task["frozen"]["scenario"]["authoringPlan"]:raise HTTPException(409,"官方场景版本已变化")
        else:
            await call(runtime._freeze_authoring_plan,task["scene"],task["frozen"]["scenario"]["authoringPlan"])
        return runtime.ok(await runtime.gateway_client.exam_request("POST",task["runId"],"start",task["frozen"]))

    @router.get("/runs/{run_id}")
    async def status(run_id:str,request:Request):
        actor=await authorize(request); await run_record(run_id,actor)
        try: result=await runtime.gateway_client.exam_request("GET",run_id)
        except runtime.EngineGatewayError:
            def recover():
                from ..domain.exam_archive_reader import read_execution
                port=archive_endpoint or Endpoint.from_env("AW_HIL_EXAM_ARCHIVE_READ")
                try:
                    try:return read_execution(port,run_id)
                    except FileNotFoundError:return None
                finally:
                    if archive_endpoint is None:port.close()
            result=await call(recover)
            if result is None:
                result=(await archive(run_id))["result"]
        return runtime.ok(result)

    @router.post("/runs/{run_id}/stop")
    async def stop(run_id:str,request:Request):
        actor=await authorize(request,True); await run_record(run_id,actor)
        return runtime.ok(await runtime.gateway_client.exam_request("POST",run_id,"stop",{}))

    @router.post("/runs/{run_id}/shadow")
    async def shadow_prepare(run_id:str,request:Request):
        actor=await authorize(request,True); await run_record(run_id,actor)
        value=await body(request)
        if set(value)!={"vehicleId","algorithmId","stableFrames","maxControlDelta"}:
            raise HTTPException(422,"影子接入须指定车辆、对象版本、连续帧数与控制量稳定范围")
        from cluster_runtime.exam_contracts import identifier,keys,number
        for key in ("vehicleId","algorithmId"): await call(identifier,value[key])
        if type(value["stableFrames"]) is not int or not 2<=value["stableFrames"]<=1000:raise HTTPException(422,"连续稳定帧数须为2到1000")
        await call(keys,value["maxControlDelta"],{"throttle","brake","steer"})
        for key,high in (("throttle",1.),("brake",1.),("steer",2.)):await call(number,value["maxControlDelta"][key],0.,high,key)
        config=await algorithm("GET","/algorithms/"+value["algorithmId"])
        if (config.get("type") not in {"control","end_to_end"} or config.get("outputMode")!="control"
                or config.get("state") not in {"ready","released"} or config.get("check",{}).get("status")!="ready"):
            raise HTTPException(409,"候选须为已体检的直接控制输出版本")
        frozen={**value,"configurationHash":config["configurationHash"]}
        return runtime.ok(await runtime.gateway_client.exam_request("POST",run_id,"shadow",frozen))

    async def shadow_action(run_id,request,action):
        actor=await authorize(request,True); await run_record(run_id,actor)
        value=await body(request)
        if set(value)!={"shadowId"}:raise HTTPException(422,"仅接受已冻结影子记录编号")
        from cluster_runtime.exam_contracts import identifier
        await call(identifier,value["shadowId"])
        return runtime.ok(await runtime.gateway_client.exam_request("POST",run_id,action,value))

    @router.post("/runs/{run_id}/shadow-activate")
    async def shadow_activate(run_id:str,request:Request):return await shadow_action(run_id,request,"shadow-activate")

    @router.post("/runs/{run_id}/shadow-cancel")
    async def shadow_cancel(run_id:str,request:Request):return await shadow_action(run_id,request,"shadow-cancel")

    @router.get("/runs/{run_id}/archive")
    async def get_archive(run_id:str,request:Request):
        actor=await authorize(request); await run_record(run_id,actor)
        return runtime.ok(await archive(run_id))

    @router.get("/runs/{run_id}/archive/manifest")
    async def get_archive_manifest(run_id:str,request:Request):
        actor=await authorize(request); await run_record(run_id,actor)
        def perform():
            from ..domain.exam_archive_reader import read_manifest
            port=archive_endpoint or Endpoint.from_env("AW_HIL_EXAM_ARCHIVE_READ")
            try:return read_manifest(port,run_id)
            finally:
                if archive_endpoint is None:port.close()
        return runtime.ok(await call(perform))

    @router.get("/runs/{run_id}/archive/frames")
    async def get_archive_frames(run_id:str,request:Request,sealSha256:str,offset:int=0,limit:int=32):
        actor=await authorize(request); await run_record(run_id,actor)
        def perform():
            from ..domain.exam_archive_reader import read_manifest,read_page
            port=archive_endpoint or Endpoint.from_env("AW_HIL_EXAM_ARCHIVE_READ")
            try:
                manifest=read_manifest(port,run_id)
                if manifest["sealSha256"]!=sealSha256:raise ValueError("归档封存与请求分页不一致")
                return read_page(port,manifest,offset,limit)
            finally:
                if archive_endpoint is None:port.close()
        return runtime.ok(await call(perform))

    @router.get("/runs/{run_id}/replay")
    async def replay(run_id:str,request:Request):
        actor=await authorize(request); await run_record(run_id,actor)
        value=await archive(run_id)
        return runtime.ok({"runId":run_id,"frozenSha256":value["frozenSha256"],"frames":value["timeline"],"source":"sealed-same-run-archive","productionAccepted":False})

    @router.get("/runs/{run_id}/evaluation")
    async def evaluation(run_id:str,request:Request):
        actor=await authorize(request); await run_record(run_id,actor)
        value=await archive(run_id)
        from modules.platform.modules.evaluation.api.exam import evaluate_exam
        result=await call(lambda:evaluate_exam(value["frozen"],value["timeline"],events=value.get("events",[]),incidents=value.get("incidents",[])))
        if value["result"]["status"]!="completed":
            result.update(status="failed",verdict="failed",runResult=value["result"])
        reference=await call(store.save_evaluation,run_id,actor,result)
        return runtime.ok({**result,"evaluationReference":reference})

    @router.get("/runs/{run_id}/comparison/{other_run_id}")
    async def comparison(run_id:str,other_run_id:str,request:Request):
        actor=await authorize(request)
        await run_record(run_id,actor)
        await run_record(other_run_id,actor)
        # Both ownership checks precede either independent archive read.
        baseline=await archive(run_id)
        candidate=await archive(other_run_id)
        from modules.platform.modules.evaluation.api.exam import compare_exam_archives
        return runtime.ok(await call(compare_exam_archives,baseline,candidate))

    return router
