"""Modeling workbench HTTP boundary (Blender true modeling + Web parametric)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse

from .bounded_http import read_json_limited
from .export_contract import ExportError
from .modeling import (BLENDER_ADDON, CONTRACT, ModelingError, ModelingStore, USER_RE,
                       dynamics_specs_payload,
                       blender_executable, blender_version, build_package, finalize_published_package, run_blender_job,
                       specs_payload, validate_params, validate_report, _atomic_json, _now, _sha)
from .modeling_ai import (AiError, fetch_external_glb, plan_external, plan_local,
                          provider_status, validate_ai_spec)
from .modeling_dynamics import DynamicsConfigError, validate_dynamics

MAX_BLEND_BYTES = 64 * 1024 * 1024


async def _prepare_ai_submit(store: ModelingStore, draft: dict):
    """Plan an AI submit. Local agent: prompt -> params + recorded semantic plan.
    External provider: official API GLB download first (501 when unconfigured,
    recorded as a failed plan step), then a Blender engineering plan."""
    try:
        spec = validate_ai_spec(draft.get("aiSpec"))
    except AiError as exc:
        raise ModelingError(exc.status, str(exc)) from exc
    draft["aiSpec"] = spec
    provider, prompt = spec["provider"], spec["prompt"]
    if provider == "local-agent":
        planned_params, steps, notes = plan_local(draft["type"], draft["params"], prompt)
        checked = validate_params(draft["type"], planned_params)
        if draft["type"] == "vehicle":
            try:
                draft["dynamics"] = validate_dynamics(draft.get("dynamics"), checked)
            except DynamicsConfigError as exc:
                raise ModelingError(
                    422, f"AI 规划参数与车辆动力学配置冲突，未静默修改：{exc}") from exc
        draft["params"] = checked
        draft["aiPlan"] = steps
        draft["sourceInfo"] = {"provider": "local-agent",
                               "providerLabel": "本地智能体（语义 API 规划）",
                               "prompt": prompt, "planningNotes": notes,
                               "generatedAt": _now(),
                               "detail": "本地规则规划语义 API 步骤，Blender 精确坐标生成并校验/自动修复；非外部生成模型"}
        draft["blenderStartMode"] = "ai-local-agent"
        return "ai", {"aiPlan": steps}
    dest = store.draft_dir(draft["id"]) / "external" / "model.glb"
    try:
        source_info = await asyncio.to_thread(fetch_external_glb, provider, prompt, dest)
    except AiError as exc:
        draft["aiPlan"] = [{"index": 1, "op": "fetch_external",
                            "args": {"provider": provider}, "status": "failed",
                            "detail": str(exc)}]
        draft["sourceInfo"] = {"provider": provider, "prompt": prompt,
                               "configured": exc.status != 501,
                               "detail": str(exc)}
        store.save(draft)
        raise ModelingError(exc.status, str(exc)) from exc
    steps = [{"index": 1, "op": "fetch_external", "args": {"provider": provider},
              "status": "succeeded",
              "detail": f"已调用 {provider} 官方 API 生成并下载 GLB"
                        f"（{source_info.get('downloadedBytes')} 字节，sha256={source_info.get('sha256')}）"}]
    steps += plan_external(draft["type"], draft["params"])
    draft["aiPlan"] = steps
    draft["sourceInfo"] = source_info
    draft["blenderStartMode"] = f"ai-{provider}"
    return "external", {"aiPlan": steps[1:], "externalGlbPath": str(dest)}


def create_modeling_router(timeout: float = 15.0):
    router = APIRouter(prefix="/api/v1/scene-editor/modeling")
    store = ModelingStore()

    def fail(exc: ModelingError):
        return JSONResponse(status_code=exc.status, content={
            "code": exc.status, "message": str(exc), "contract": CONTRACT,
            "engineVerified": False, "productionAccepted": False, "data": None})

    def ok(data, status=200):
        return JSONResponse(status_code=status, content={
            "code": 0, "message": "成功", "contract": CONTRACT, "data": data})

    def user(request: Request) -> str:
        # Existing auth compatibility: the editor-session cookie (token) is
        # verified by middleware and injected as X-AW-User + Authorization
        # Bearer; trusted-proxy / Blender addon calls send X-AW-User directly
        # (optionally with a single Bearer token). A bare Authorization header
        # without X-AW-User is not verifiable here and is rejected, not trusted.
        identities = request.headers.getlist("x-aw-user")
        authorizations = request.headers.getlist("authorization")
        if len(authorizations) > 1 or (authorizations and not (
                authorizations[0].startswith("Bearer ") and authorizations[0][7:].strip())):
            raise ModelingError(401, "建模工作台登录身份无效")
        if len(identities) != 1 or not USER_RE.fullmatch(identities[0]):
            raise ModelingError(401, "建模工作台需要登录身份")
        return identities[0]

    async def body(request: Request) -> dict:
        try:
            data = await read_json_limited(request, 1024 * 1024, timeout)
        except ExportError as exc:
            raise ModelingError(exc.status, str(exc)) from exc
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ModelingError(422, "请求须为 JSON 对象")
        return data

    @router.get("/specs")
    async def specs(request: Request):
        try:
            user(request)
            try:
                executable = blender_executable()
                tool = {"available": True, "version": blender_version(executable),
                        "executable": str(executable)}
            except ModelingError as exc:
                tool = {"available": False, "version": None, "detail": str(exc)}
            return ok({"types": specs_payload(), "dynamics": dynamics_specs_payload(), "blender": tool,
                       "aiProviders": provider_status(),
                       "carlaImport": {"status": "blocked",
                                       "detail": "UE 蓝图生成/Cook/Pak/服务端挂载未接入，engineVerified=false"}})
        except ModelingError as exc:
            return fail(exc)

    @router.get("/drafts")
    async def list_drafts(request: Request):
        try:
            user(request)
            return ok({"drafts": store.list_drafts()})
        except ModelingError as exc:
            return fail(exc)

    @router.post("/drafts")
    async def create_draft(request: Request):
        try:
            author = user(request)
            data = await body(request)
            draft = store.create_draft(name=data.get("name") or "", kind=data.get("type") or "",
                                       route=data.get("route") or "parametric",
                                       params=data.get("params") or {}, author=author,
                                       dynamics=data.get("dynamics"), ai_spec=data.get("aiSpec"))
            return ok(draft, 201)
        except ModelingError as exc:
            return fail(exc)

    @router.get("/drafts/{draft_id}")
    async def get_draft(request: Request, draft_id: str):
        try:
            user(request)
            return ok(store.public(store.load(draft_id)))
        except ModelingError as exc:
            return fail(exc)

    @router.put("/drafts/{draft_id}")
    async def update_draft(request: Request, draft_id: str):
        try:
            user(request)
            data = await body(request)
            return ok(store.update_draft(draft_id, name=data.get("name"),
                                         params=data.get("params"),
                                         expected_revision=data.get("expectedRevision"),
                                         dynamics=data.get("dynamics"),
                                         ai_spec=data.get("aiSpec")))
        except ModelingError as exc:
            return fail(exc)

    @router.post("/drafts/{draft_id}/duplicate")
    async def duplicate(request: Request, draft_id: str):
        try:
            return ok(store.duplicate(draft_id, user(request)), 201)
        except ModelingError as exc:
            return fail(exc)

    @router.post("/drafts/{draft_id}/blender-session")
    async def blender_session(request: Request, draft_id: str):
        """Launch Blender. New Blender-route source is pure blank by default.

        The former guide skeleton is added only when the request explicitly
        sets referenceGuide=true; it is never a from-scratch template.
        """
        try:
            author = user(request)
            data = await body(request)
            reference_guide = data.get("referenceGuide", False)
            if not isinstance(reference_guide, bool):
                raise ModelingError(422, "referenceGuide 须为布尔值，默认 false 纯空白从0建模")
            draft = store.load(draft_id)
            blend = store.draft_dir(draft_id) / "source.blend"
            created_blank = False
            reference_guide_added = False
            if not blend.is_file():
                mode = "reference" if reference_guide else "blank"
                await asyncio.to_thread(run_blender_job, mode, draft, store)
                created_blank = not reference_guide
                reference_guide_added = reference_guide
                draft["blenderStartMode"] = ("reference-guide-optional" if reference_guide
                                             else "blank-from-scratch")
            elif reference_guide:
                await asyncio.to_thread(run_blender_job, "add-reference", draft, store)
                reference_guide_added = True
            if reference_guide:
                draft["referenceGuideUsed"] = True
            executable = blender_executable()
            version = blender_version(executable)
            env = {k: v for k, v in os.environ.items()
                   if k in ("PATH", "HOME", "DISPLAY", "XAUTHORITY", "SystemRoot", "TEMP", "TMP")}
            base = os.environ.get("SCENE_EDITOR_PUBLIC_ORIGIN", "http://127.0.0.1:8010")
            env.update({"AWHIL_MODELING_API": base, "AWHIL_MODELING_DRAFT": draft_id,
                        "AWHIL_MODELING_USER": author,
                        "AWHIL_MODELING_PLATFORM": base.rstrip("/") + "/modeling"})
            process = subprocess.Popen(
                [str(executable), str(blend), "--python", str(BLENDER_ADDON)],
                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
            draft["status"] = "editing"
            draft["sourceSha256"] = _sha(blend)
            store.save(draft)
            detail = ("已按主动选择添加辅助参考并启动 Blender；辅助参考不是模型，校验与导出会排除"
                      if reference_guide else
                      "已启动工作站 Blender 纯空白从0建模：无车身/骨骼/轮位/碰撞占位/集合模板；"
                      "左侧 AWHIL建模 面板可保存/提交校验")
            return ok({"draftId": draft_id, "blendPath": str(blend), "pid": process.pid,
                       "blenderVersion": version, "createdBlank": created_blank,
                       "startMode": draft.get("blenderStartMode"),
                       "referenceGuideRequested": reference_guide,
                       "referenceGuideAdded": reference_guide_added,
                       "addon": str(BLENDER_ADDON), "detail": detail})
        except ModelingError as exc:
            return fail(exc)
        except OSError as exc:
            return fail(ModelingError(501, f"Blender GUI 启动失败：{exc}"))

    @router.put("/drafts/{draft_id}/source-blend")
    async def upload_blend(request: Request, draft_id: str):
        try:
            user(request)
            draft = store.load(draft_id)
            if draft["status"] in ("published", "approved", "ready_for_review"):
                raise ModelingError(409, "已签核/发布草稿不可替换源文件")
            expected = request.headers.getlist("x-expected-revision")
            expected_revision = None
            if expected:
                if len(expected) != 1 or not expected[0].strip().isdigit():
                    raise ModelingError(422, "X-Expected-Revision 须为草稿 revision 整数")
                expected_revision = int(expected[0])
                if expected_revision != draft["revision"]:
                    raise ModelingError(
                        409, f"草稿已被他人修改（期望 revision={expected_revision}，"
                             f"当前 revision={draft['revision']}），请刷新后重试")
            hashes = request.headers.getlist("x-asset-sha256")
            target = store.draft_dir(draft_id) / "source.blend"
            tmp = target.with_suffix(".blend.upload")
            digest, total = hashlib.sha256(), 0
            with tmp.open("wb") as stream:
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > MAX_BLEND_BYTES:
                        tmp.unlink(missing_ok=True)
                        raise ModelingError(413, ".blend 超过 64 MiB")
                    digest.update(chunk)
                    stream.write(chunk)
            if not total or (hashes and digest.hexdigest() != hashes[0]):
                tmp.unlink(missing_ok=True)
                raise ModelingError(422, ".blend 为空或 SHA-256 不一致")
            if expected_revision is not None:
                current = store.load(draft_id)
                if current["revision"] != expected_revision:
                    tmp.unlink(missing_ok=True)
                    raise ModelingError(
                        409, f"上传期间草稿已被他人修改（当前 revision={current['revision']}），"
                             "未覆盖源文件，请刷新后重试")
                draft = current
            tmp.replace(target)
            draft["sourceSha256"] = digest.hexdigest()
            draft["status"] = "editing"
            draft["revision"] += 1
            return ok(store.save(draft))
        except ModelingError as exc:
            return fail(exc)

    @router.post("/drafts/{draft_id}/submit")
    async def submit(request: Request, draft_id: str):
        try:
            user(request)
            draft = store.load(draft_id)
            key = request.headers.get("idempotency-key", "")
            if key and draft.get("idempotency", {}).get("submit") == key \
                    and draft["status"] in ("ready_for_review", "validation_failed"):
                return ok(store.public(draft))
            if draft["status"] in ("published", "approved", "ready_for_review"):
                raise ModelingError(409, f"状态 {draft['status']} 不可重复提交校验")
            extra = None
            if draft["route"] == "ai":
                mode, extra = await _prepare_ai_submit(store, draft)
            elif draft["route"] == "parametric":
                mode = "parametric"
            else:
                mode = "inspect"
                if not (store.draft_dir(draft_id) / "source.blend").is_file():
                    raise ModelingError(422, "Blender 路线尚无 source.blend，请先打开 Blender 建模或上传 .blend")
            draft["status"] = "validating"
            store.save(draft)
            try:
                report = await asyncio.to_thread(run_blender_job, mode, draft, store, extra)
            except ModelingError as exc:
                draft["status"] = "validation_failed"
                if draft["route"] == "ai":
                    steps = list(draft.get("aiPlan") or [])
                    steps.append({"index": len(steps) + 1, "op": "blender_job",
                                  "args": {"mode": mode}, "status": "failed",
                                  "detail": str(exc)})
                    draft["aiPlan"] = steps
                store.save(draft)
                raise
            if draft["route"] == "ai":
                executed = report.get("aiPlan") or []
                fetch_steps = [s for s in (draft.get("aiPlan") or [])
                               if s.get("op") == "fetch_external"]
                merged = fetch_steps + executed
                for index, step in enumerate(merged, 1):
                    step["index"] = index
                draft["aiPlan"] = merged or draft.get("aiPlan") or []
                if report.get("sourceInfo"):
                    draft["sourceInfo"] = report["sourceInfo"]
            validation = validate_report(draft, report)
            draft["validation"] = validation
            draft["sourceSha256"] = _sha(store.draft_dir(draft_id) / "source.blend")
            if validation["passed"]:
                build_package(store, draft, validation)
                draft["status"] = "ready_for_review"
            else:
                draft["status"] = "validation_failed"
            if key:
                draft.setdefault("idempotency", {})["submit"] = key
            draft["revision"] += 1
            return ok(store.save(draft))
        except ModelingError as exc:
            return fail(exc)

    @router.post("/drafts/{draft_id}/review")
    async def review(request: Request, draft_id: str):
        try:
            reviewer = user(request)
            data = await body(request)
            draft = store.load(draft_id)
            if draft["status"] != "ready_for_review":
                raise ModelingError(409, "只有待签核模型可签核")
            decision = data.get("decision")
            if decision not in ("approved", "rejected"):
                raise ModelingError(422, "签核决定须为 approved/rejected")
            draft["review"] = {"decision": decision, "reviewer": reviewer,
                               "note": str(data.get("note") or "")[:500], "at": _now()}
            draft["status"] = decision
            draft["revision"] += 1
            return ok(store.save(draft))
        except ModelingError as exc:
            return fail(exc)

    @router.post("/drafts/{draft_id}/publish")
    async def publish(request: Request, draft_id: str):
        try:
            user(request)
            draft = store.load(draft_id)
            if draft["status"] != "approved":
                raise ModelingError(409, "只有人工签核通过的模型可发布")
            package = store.draft_dir(draft_id) / "package.zip"
            manifest_path = store.draft_dir(draft_id) / "manifest.json"
            if not package.is_file() or not manifest_path.is_file():
                raise ModelingError(409, "资产包缺失，请重新提交校验")
            base = store.root / "published" / draft["modelId"]
            existing = sorted(int(p.name[1:]) for p in base.glob("v*")
                              if p.name[1:].isdigit()) if base.is_dir() else []
            version = (existing[-1] + 1) if existing else 1
            target = base / f"v{version}"
            finalize_published_package(store, draft, version, target)
            draft["status"] = "published"
            draft["publishedVersion"] = version
            draft["revision"] += 1
            return ok(store.save(draft))
        except ModelingError as exc:
            return fail(exc)

    @router.get("/published")
    async def published(request: Request):
        try:
            user(request)
            rows = []
            base = store.root / "published"
            if base.is_dir():
                for manifest_path in sorted(base.glob("*/v*/manifest.json")):
                    rows.append(json.loads(manifest_path.read_text(encoding="utf-8")))
            return ok({"models": rows})
        except ModelingError as exc:
            return fail(exc)

    @router.get("/drafts/{draft_id}/model.glb")
    async def model_glb(request: Request, draft_id: str):
        try:
            user(request)
            store.load(draft_id)
            path = store.draft_dir(draft_id) / "build" / "model.glb"
            if not path.is_file():
                raise ModelingError(404, "model.glb 尚未生成，请先提交生成与校验")
            return FileResponse(path, filename=f"{draft_id}-model.glb",
                                media_type="model/gltf-binary",
                                headers={"X-Model-Sha256": _sha(path)})
        except ModelingError as exc:
            return fail(exc)

    @router.get("/drafts/{draft_id}/package")
    async def package(request: Request, draft_id: str):
        try:
            user(request)
            store.load(draft_id)
            path = store.draft_dir(draft_id) / "package.zip"
            if not path.is_file():
                raise ModelingError(404, "资产包尚未生成，请先提交校验")
            return FileResponse(path, filename=f"{draft_id}-model-package.zip",
                                media_type="application/zip")
        except ModelingError as exc:
            return fail(exc)

    @router.post("/published/{model_id}/v{version}/bind")
    async def bind(request: Request, model_id: str, version: int):
        try:
            user(request)
            data = await body(request)
            manifest_path = store.root / "published" / model_id / f"v{version}" / "manifest.json"
            if not manifest_path.is_file():
                raise ModelingError(409, "只能绑定已发布的精确模型版本，草稿/待签核模型被拒绝")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            return ok({"modelId": model_id, "version": version, "type": manifest["type"],
                       "scenarioId": data.get("scenarioId"), "taskId": data.get("taskId"),
                       "packageSha256": manifest.get("packageSha256"),
                       "dynamicsSnapshot": manifest.get("dynamicsSnapshot"),
                       "dynamicsBinding": manifest.get("dynamicsBinding"),
                       "formalDynamicsBinding": None,
                       "formalTaskBlockedReason": "新建模车辆尚无 CARLA 蓝图与主平台动力学档案资源，动力学仅冻结未生效",
                       "engineVerified": False,
                       "detail": "已绑定精确模型版本与动力学快照；CARLA 蓝图导入未完成前不得正式运行"})
        except ModelingError as exc:
            return fail(exc)

    @router.post("/published/{model_id}/v{version}/import-carla")
    async def import_carla(request: Request, model_id: str, version: int):
        try:
            user(request)
            manifest_path = store.root / "published" / model_id / f"v{version}" / "manifest.json"
            if not manifest_path.is_file():
                raise ModelingError(404, "已发布模型版本不存在")
            return JSONResponse(status_code=501, content={
                "code": 501, "contract": CONTRACT, "engineVerified": False,
                "productionAccepted": False,
                "message": "CARLA 导入 blocked：UE 工程自动化导入、蓝图/PhysicsAsset 绑定、Cook/Pak、服务端挂载刷新未接入",
                "data": {"modelId": model_id, "version": version, "importStatus": "blocked",
                         "missing": ["UE import automation", "Blueprint/PhysicsAsset binding",
                                     "Cook/Pak deployment", "server mount refresh",
                                     "Actor spawn readback"]}})
        except ModelingError as exc:
            return fail(exc)

    return router
