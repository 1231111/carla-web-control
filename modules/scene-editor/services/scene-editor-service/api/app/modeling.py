"""Modeling workbench domain: drafts, parametric specs, Blender jobs, publish.

Storage is a candidate file store (SCENE_EDITOR_MODELING_HOME). Authoritative
publication belongs exclusively to the platform ActorAsset registry.
CARLA/UE import is not implemented here and is reported as blocked, never faked.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import Path
from .local_paths import machine_file

from .modeling_ai import AiError, validate_ai_spec
from .modeling_dynamics import (DynamicsConfigError, build_snapshot,
                                default_dynamics, specs_payload as dynamics_specs_payload,
                                validate_dynamics)

ROOT = Path(__file__).resolve().parents[2]
BLENDER_SCRIPT = ROOT / "tools/blender/modeling.py"
BLENDER_ADDON = ROOT / "tools/blender/awhil_modeling_addon.py"
CONTRACT = "aw-hil.modeling/1"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
USER_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")
_LOCK = threading.RLock()

# param: (label, unit, min, max, default, step)
PARAM_SPECS: dict[str, dict[str, tuple]] = {
    "person": {
        "height": ("身高", "m", 1.2, 2.1, 1.75, 0.01),
        "build": ("体型系数", "", 0.7, 1.5, 1.0, 0.05),
    },
    "vehicle": {
        "length": ("车长", "m", 2.5, 6.5, 4.7, 0.05),
        "width": ("车宽", "m", 1.4, 2.6, 1.86, 0.02),
        "height": ("车高", "m", 1.2, 2.4, 1.48, 0.02),
        "wheelbase": ("轴距", "m", 1.8, 4.2, 2.8, 0.05),
        "track": ("轮距", "m", 1.1, 2.2, 1.6, 0.02),
        "wheelRadius": ("轮半径", "m", 0.22, 0.55, 0.33, 0.01),
        "wheelWidth": ("轮宽", "m", 0.14, 0.4, 0.23, 0.01),
    },
    "traffic-light": {
        "poleHeight": ("灯杆高度", "m", 2.5, 7.0, 4.2, 0.1),
        "armLength": ("横臂长度", "m", 0.0, 6.0, 2.5, 0.1),
        "headCount": ("灯头数量", "个", 1, 3, 1, 1),
        "lampRadius": ("灯面半径", "m", 0.08, 0.25, 0.14, 0.01),
    },
    "building": {
        "length": ("长度", "m", 4, 60, 18, 0.5),
        "width": ("宽度", "m", 4, 40, 12, 0.5),
        "height": ("高度", "m", 3, 60, 15, 0.5),
        "floors": ("层数", "层", 1, 20, 4, 1),
    },
    "obstacle": {
        "length": ("长度", "m", 0.5, 6, 2.0, 0.1),
        "width": ("宽度", "m", 0.2, 2, 0.5, 0.05),
        "height": ("高度", "m", 0.3, 2, 0.8, 0.05),
    },
}
TYPE_LABELS = {"person": "行人", "vehicle": "车辆", "traffic-light": "交通灯",
               "building": "建筑", "obstacle": "障碍物"}
COLOR_TYPES = {"person", "vehicle", "building", "obstacle"}
STATUSES = ("draft", "editing", "submitted", "validating", "validation_failed",
            "ready_for_review", "approved", "rejected", "publishing", "published",
            "importing", "engine_verified", "import_failed")


class ModelingError(Exception):
    def __init__(self, status: int, message: str, *, cleanup_confirmed=True, outcome_unknown=False):
        super().__init__(message)
        self.status = status
        self.cleanup_confirmed = cleanup_confirmed
        self.outcome_unknown = outcome_unknown


def source_declaration(value=None):
    """An author's explicit declaration, frozen with source bytes and review."""
    if value is None:
        return {'mode': 'self-authored'}
    if type(value) is not dict:
        raise ModelingError(422, '模型来源声明无效')
    if value == {'mode': 'self-authored'}:
        return dict(value)
    fields = {'mode', 'author', 'origin', 'licenseName', 'licenseReference', 'changes', 'licenseConfirmed'}
    if set(value) != fields or value.get('mode') != 'external' or value.get('licenseConfirmed') is not True:
        raise ModelingError(422, '导入外部模型须明确确认原作者、来源、使用授权和变更记录')
    if any(type(value[k]) is not str or not value[k].strip() or len(value[k]) > 2048
           for k in fields - {'mode', 'licenseConfirmed'}):
        raise ModelingError(422, '外部模型来源声明字段须为1–2048字')
    return {k: v.strip() if isinstance(v, str) else v for k, v in value.items()}


def store_root() -> Path:
    configured = os.environ.get("SCENE_EDITOR_MODELING_HOME", "")
    root = Path(configured) if configured else machine_file(".modeling")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_json(path: Path, data: dict) -> None:
    with _LOCK:
        _write_json(path, data)


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with tmp.open('w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def canonical_sha(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def require_revision(draft, expected):
    if type(expected) is not int:
        raise ModelingError(428, '必须携带 expectedRevision，不能无条件覆盖草稿')
    if draft['revision'] != expected:
        raise ModelingError(409, '草稿修订冲突，原内容保留，请重新读回')


def default_params(kind: str) -> dict:
    params = {key: spec[4] for key, spec in PARAM_SPECS[kind].items()}
    if kind in COLOR_TYPES:
        params["color"] = {"person": "#2563eb", "vehicle": "#b91c1c",
                           "building": "#8a8f98", "obstacle": "#e5e7eb"}[kind]
    if kind == "person":
        params["animation"] = "walk"
    return params


def validate_params(kind: str, raw) -> dict:
    if kind not in PARAM_SPECS:
        raise ModelingError(422, f"未知模型类型 {kind}")
    if not isinstance(raw, dict):
        raise ModelingError(422, "参数须为对象")
    params = default_params(kind)
    for key, value in raw.items():
        if key in PARAM_SPECS[kind]:
            label, unit, low, high, _default, _step = PARAM_SPECS[kind][key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ModelingError(422, f"{label} 须为有限数值")
            if value < low or value > high:
                raise ModelingError(422, f"{label} 超出范围 {low}–{high}{unit}，未静默截断")
            params[key] = int(value) if float(value).is_integer() and key in ("headCount", "floors") else float(value)
        elif key == "color" and kind in COLOR_TYPES:
            if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                raise ModelingError(422, "颜色须为 #RRGGBB")
            params[key] = value.lower()
        elif key == "animation" and kind == "person":
            if value not in ("stand", "walk", "run"):
                raise ModelingError(422, "动画只支持 stand/walk/run")
            params[key] = value
        else:
            raise ModelingError(422, f"参数 {key} 不属于{TYPE_LABELS[kind]}参数范围")
    if kind == "vehicle":
        if params["wheelbase"] >= params["length"]:
            raise ModelingError(422, "轴距必须小于车长")
        if params["track"] + params["wheelWidth"] > params["width"] + 0.2:
            raise ModelingError(422, "轮距加轮宽超出车宽过多")
    return params


def specs_payload() -> dict:
    return {kind: {"label": TYPE_LABELS[kind],
                   "params": {key: {"label": s[0], "unit": s[1], "min": s[2], "max": s[3],
                                    "default": s[4], "step": s[5]}
                              for key, s in PARAM_SPECS[kind].items()},
                   "color": kind in COLOR_TYPES,
                   "animation": kind == "person"}
            for kind in PARAM_SPECS}


class ModelingStore:
    def __init__(self, root: Path | None = None):
        self.root = root or store_root()

    @contextmanager
    def transaction(self):
        # Deployment admits one writer process (same as the platform JSON store).
        # Keep load/check/mutate/save in one critical section, never across await.
        with _LOCK:
            yield

    def invalidate(self, draft):
        draft.update(validation=None, review=None, generated=None)

    def draft_dir(self, draft_id: str) -> Path:
        if not ID_RE.fullmatch(draft_id or ""):
            raise ModelingError(422, "草稿编号无效")
        return self.root / "drafts" / draft_id

    def create_draft(self, *, name: str, kind: str, route: str, params, author: str, dynamics=None, ai_spec=None, creation_request=None, source_declaration_value=None) -> dict:
        if kind not in PARAM_SPECS:
            raise ModelingError(422, "模型类型无效")
        if route not in ("blender", "parametric", "ai"):
            raise ModelingError(422, "建模路线只支持 blender/parametric/ai")
        declaration = source_declaration(source_declaration_value)
        if declaration['mode'] == 'external' and route != 'blender':
            raise ModelingError(422, '外部原件声明适用于 Blender 导入路线')
        checked_ai_spec = None
        if route == "ai":
            try:
                checked_ai_spec = validate_ai_spec(ai_spec)
            except AiError as exc:
                raise ModelingError(exc.status, str(exc)) from exc
        elif ai_spec not in (None, {}):
            raise ModelingError(422, "只有 AI 建模路线可配置 aiSpec")
        name = (name or "").strip()
        if not name or len(name) > 80:
            raise ModelingError(422, "模型名称须为 1–80 字")
        checked_params = validate_params(kind, params or {})
        try:
            checked_dynamics = (validate_dynamics(dynamics, checked_params)
                                if kind == "vehicle" else None)
        except DynamicsConfigError as exc:
            raise ModelingError(422, str(exc)) from exc
        if kind != "vehicle" and dynamics not in (None, {}):
            raise ModelingError(422, "只有车辆模型可配置车辆动力学")
        draft_id = "mdl-" + uuid.uuid4().hex[:12]
        draft = {
            "id": draft_id, "modelId": draft_id, "name": name, "type": kind,
            "typeLabel": TYPE_LABELS[kind], "route": route, "status": "draft",
            "revision": 1, "params": checked_params, "dynamics": checked_dynamics,
            "author": author, "createdAt": _now(), "updatedAt": _now(),
            "validation": None, "review": None, "publishedVersion": None,
            "importStatus": "not_imported", "engineVerified": False,
            "productionAccepted": False, "sourceSha256": None, "idempotency": {},
            "blenderStartMode": ("blank-from-scratch" if route == "blender"
                                 else f"ai-{checked_ai_spec['provider']}" if route == "ai"
                                 else "parametric"),
            "referenceGuideUsed": False,
            "aiSpec": checked_ai_spec, "aiPlan": [], "sourceInfo": None,
            "creationRequestId": creation_request,
            "sourceDeclaration": declaration,
        }
        with _LOCK:
            _atomic_json(self.draft_dir(draft_id) / "draft.json", draft)
        return self.public(draft)

    def load(self, draft_id: str) -> dict:
        with self.transaction():
            path = self.draft_dir(draft_id) / "draft.json"
            if not path.is_file():
                raise ModelingError(404, "建模草稿不存在")
            return json.loads(path.read_text(encoding="utf-8"))

    def save(self, draft: dict) -> dict:
        draft["updatedAt"] = _now()
        with _LOCK:
            _atomic_json(self.draft_dir(draft["id"]) / "draft.json", draft)
        return self.public(draft)

    def list_drafts(self) -> list[dict]:
        with self.transaction():
            return self._list_drafts()

    def _list_drafts(self) -> list[dict]:
        base = self.root / "drafts"
        rows = []
        if base.is_dir():
            for path in sorted(base.glob("*/draft.json")):
                try:
                    rows.append(self.public(json.loads(path.read_text(encoding="utf-8"))))
                except (OSError, ValueError):
                    continue
        return sorted(rows, key=lambda r: r["updatedAt"], reverse=True)

    def public(self, draft: dict) -> dict:
        row = {k: v for k, v in draft.items() if k != "idempotency"}
        blend = self.draft_dir(draft["id"]) / "source.blend"
        row.setdefault("blenderStartMode",
                       "blank-from-scratch" if row.get("route") == "blender" else "parametric")
        row.setdefault("referenceGuideUsed", False)
        row.setdefault("aiSpec", None)
        row.setdefault("aiPlan", [])
        row.setdefault("sourceInfo", None)
        row["hasSourceBlend"] = blend.is_file()
        row["sourceBlendBytes"] = blend.stat().st_size if blend.is_file() else 0
        return row

    def update_draft(self, draft_id: str, *, name, params, expected_revision, dynamics=None, ai_spec=None, operation_key=None, source_declaration_value=None) -> dict:
        with self.transaction():
            return self._update_draft(draft_id, name=name, params=params,
                                      expected_revision=expected_revision,
                                      dynamics=dynamics, ai_spec=ai_spec, operation_key=operation_key, source_declaration_value=source_declaration_value)

    def _update_draft(self, draft_id: str, *, name, params, expected_revision, dynamics=None, ai_spec=None, operation_key=None, source_declaration_value=None) -> dict:
        draft = self.load(draft_id)
        if draft["status"] in ("published", "publishing", "approved", "ready_for_review", "validating", "submitted"):
            raise ModelingError(409, f"状态 {draft['status']} 的草稿不可直接修改，请先退回或新建变体")
        require_revision(draft, expected_revision)
        if source_declaration_value is not None:
            declaration = source_declaration(source_declaration_value)
            if declaration['mode'] == 'external' and draft['route'] != 'blender':
                raise ModelingError(422, '外部原件声明适用于 Blender 导入路线')
            draft['sourceDeclaration'] = declaration
            draft.pop('license', None)
        if name is not None:
            name = str(name).strip()
            if not name or len(name) > 80:
                raise ModelingError(422, "模型名称须为 1–80 字")
            draft["name"] = name
        next_params = validate_params(draft["type"], params) if params is not None else draft["params"]
        next_dynamics = dynamics if dynamics is not None else draft.get("dynamics")
        if draft["type"] == "vehicle":
            try:
                draft["dynamics"] = validate_dynamics(next_dynamics, next_params)
            except DynamicsConfigError as exc:
                raise ModelingError(422, str(exc)) from exc
        elif dynamics not in (None, {}):
            raise ModelingError(422, "只有车辆模型可配置车辆动力学")
        if ai_spec is not None:
            if draft["route"] != "ai":
                raise ModelingError(422, "只有 AI 建模路线可配置 aiSpec")
            try:
                draft["aiSpec"] = validate_ai_spec(ai_spec)
            except AiError as exc:
                raise ModelingError(exc.status, str(exc)) from exc
            draft["aiPlan"] = []
            draft["sourceInfo"] = None
        draft["params"] = next_params
        draft["status"] = "editing"
        draft["revision"] += 1
        self.invalidate(draft)
        draft['lastOperation'] = {'action': 'update', 'operationId': operation_key}
        return self.save(draft)

    def duplicate(self, draft_id: str, author: str, creation_request=None) -> dict:
        source = self.load(draft_id)
        return self.create_draft(name=source["name"] + " 变体", kind=source["type"],
                                 route=source["route"], params=source["params"], author=author,
                                 source_declaration_value=source.get('sourceDeclaration'),
                                 dynamics=source.get("dynamics"),
                                 ai_spec=source.get("aiSpec"), creation_request=creation_request)


def blender_executable() -> Path:
    configured = os.environ.get("SCENE_EDITOR_MODELING_BLENDER") or os.environ.get("SCENE_EDITOR_BLENDER", "")
    candidates = [configured] if configured else []
    found = shutil.which("blender")
    if found:
        candidates.append(found)
    for candidate in candidates:
        path = Path(candidate)
        if path.is_absolute() and path.is_file() and not path.is_symlink():
            return path
    raise ModelingError(501, "Blender 未接入：请在工作站安装 Blender 并配置 SCENE_EDITOR_MODELING_BLENDER")


def blender_version(executable: Path) -> str:
    try:
        done = subprocess.run([str(executable), "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ModelingError(501, f"Blender 版本探针失败：{exc.__class__.__name__}") from exc
    first = (done.stdout or "").splitlines()[0] if done.stdout else ""
    if done.returncode != 0 or not first.startswith("Blender "):
        raise ModelingError(501, "Blender 版本探针未返回有效版本")
    return first.strip()


def run_blender_job(mode: str, draft: dict, store: ModelingStore, extra: dict | None = None) -> dict:
    """Use the existing bounded process-tree owner and shared Blender quota."""
    import asyncio
    from .blender_pipeline import _SLOT, LOCKED_EXECUTABLE_SHA256, LOCKED_VERSION, _environment
    from .tool_process import run_process
    executable = blender_executable()
    if _sha(executable) != LOCKED_EXECUTABLE_SHA256:
        raise ModelingError(501, 'Blender executable differs from the approved 4.5.18 LTS lock')
    if not BLENDER_SCRIPT.is_file():
        raise ModelingError(501, 'Modeling Blender script is missing from this installation')
    if not _SLOT.acquire(blocking=False):
        raise ModelingError(503, 'Blender execution slot busy or cleanup unconfirmed')
    cleanup = True
    try:
        draft_dir = store.draft_dir(draft['id'])
        out_dir = draft_dir / 'build'
        out_dir.mkdir(parents=True, exist_ok=True)
        details = dict(extra or {})
        cancelled = details.pop('_cancel', None)
        job = {'type': draft['type'], 'name': draft['name'], 'params': draft['params'],
               'blendPath': str(draft_dir / 'source.blend'), 'outDir': str(out_dir),
               'aiSpec': draft.get('aiSpec'), 'sourceInfo': draft.get('sourceInfo'), **details}
        job_path = draft_dir / 'job.json'
        _atomic_json(job_path, job)
        cleanup = False
        process = asyncio.run(run_process(
            [str(executable), '-b', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1', '--python', str(BLENDER_SCRIPT), '--', mode, str(job_path)],
            cwd=draft_dir, timeout=300, max_output=256 * 1024,
            cancel_event=cancelled, env=_environment()))
        cleanup = process.get('cleanupConfirmed') is True
        if not cleanup:
            raise ModelingError(503, 'Blender process cleanup unconfirmed; execution remains locked', cleanup_confirmed=False)
        if process.get('status') != 'ran' or process.get('exitCode') != 0:
            raise ModelingError(504 if process.get('status') == 'timeout' else 422,
                                'Blender generation failed: ' + str(process.get('detail') or process.get('stderr', ''))[-800:])
        report_path = out_dir / 'report.json'
        if not report_path.is_file() or report_path.stat().st_size > 4 * 1024 * 1024:
            raise ModelingError(422, 'Blender did not produce a bounded report')
        report = json.loads(report_path.read_text(encoding='utf-8'))
        report['probedVersion'] = 'Blender ' + LOCKED_VERSION
        report['process'] = {k: process.get(k) for k in ('status', 'exitCode', 'cleanupConfirmed', 'durationMs')}
        _atomic_json(report_path, report)
        return report
    except Exception as exc:
        if not cleanup and not isinstance(exc, ModelingError):
            raise ModelingError(503, 'Blender process cleanup unconfirmed; execution remains locked', cleanup_confirmed=False) from exc
        raise
    finally:
        if cleanup:
            _SLOT.release()


def validate_report(draft: dict, report: dict) -> dict:
    checks = []

    def check(name, passed, detail):
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    check("导出文件重开回读", report.get("exportReadback", {}).get("passed") is True, "GLB/FBX independent import")
    check('源坐标声明', report.get('sourceFrameDeclared') is True,
          '源场景须显式声明米制、+X前向、+Z向上，单位比例为1；不根据文件扩展名推测')
    kind, params = draft["type"], draft["params"]
    check("网格存在", report.get("meshCount", 0) > 0, f"meshCount={report.get('meshCount')}")
    dims = report.get("dimensions") or [0, 0, 0]
    check("尺寸为正", all(d > 0.01 for d in dims), f"dimensions={dims}")
    bounds = report.get("bounds") or {}
    min_z = (bounds.get("min") or [0, 0, 0])[2]
    check("原点落地", min_z >= -0.05, f"minZ={min_z:.3f}m")
    check("材质存在", bool(report.get("materials")), f"materials={report.get('materials')}")
    check("碰撞体存在", bool(report.get("collision")), f"collision={report.get('collision')}")
    if report.get("referenceObjects"):
        check("辅助参考不计入模型", True,
              f"referenceObjects={report.get('referenceObjects')} 已排除校验与导出")
    check("面数预算", 0 < report.get("polygonCount", 0) <= 500_000,
          f"polygons={report.get('polygonCount')}")
    mapped = report.get('semanticMap') is not None
    if mapped:
        semantics = report.get('semanticReadback') or {}
        check('原件语义映射与实际几何蒙皮', semantics.get('passed') is True, str(semantics.get('checks')))
    if kind == "person" and not mapped:
        bones = set(report.get("bones") or [])
        required = {"hips", "spine", "head", "upper_arm.L", "thigh.L", "shin.R"}
        check("行人骨骼", required <= bones, f"missing={sorted(required - bones)}")
        check("行人动画", bool(report.get("animations")), f"animations={report.get('animations')}")
        if draft["route"] in ("parametric", "ai"):
            check("身高回读", abs(dims[2] - params["height"]) <= 0.06,
                  f"expected={params['height']} actual={dims[2]:.3f}")
    if kind == "vehicle" and not mapped:
        parts = report.get("parts") or []
        wheels = [p for p in parts if p.startswith("wheel_")]
        check("四轮部件", len(wheels) >= 4, f"wheels={wheels}")
        if draft["route"] in ("parametric", "ai"):
            check("车长回读", abs(dims[0] - params["length"]) <= 0.06,
                  f"expected={params['length']} actual={dims[0]:.3f}")
            check("车高回读", abs(dims[2] - params["height"]) <= 0.08,
                  f"expected={params['height']} actual={dims[2]:.3f}")
    if kind == "traffic-light" and not mapped:
        parts = report.get("parts") or []
        lamps = [p for p in parts if p.startswith("lamp_")]
        check("三色灯面", len(lamps) >= 3, f"lamps={lamps}")
    if kind == "vehicle":
        try:
            geometry = report.get('measuredGeometry')
            check('动力学使用实测几何', type(geometry) is dict and
                  set(geometry) == {'length','width','height','wheelbase','track','wheelRadius','wheelWidth'} and
                  all(type(v) in (int,float) and math.isfinite(v) and v > 0 for v in geometry.values()), str(geometry))
            config = validate_dynamics(draft.get("dynamics"), geometry or params)
            check("车辆动力学配置", True,
                  f"target={config['targetCarlaVersion']} params={sorted(config['params'])} configured_not_applied")
            if config["params"]:
                check("动力学参数来源", bool(config["source"]), config["source"])
        except DynamicsConfigError as exc:
            check("车辆动力学配置", False, str(exc))
    if draft["route"] == "ai":
        steps = report.get("aiPlan") or draft.get("aiPlan") or []
        failed_steps = [s for s in steps if s.get("status") == "failed"
                        and s.get("op") != "validate_model"]
        check("AI 计划步骤执行", bool(steps) and not failed_steps,
              f"steps={[(s.get('op'), s.get('status')) for s in steps]}")
        semantic = report.get("semanticValidation") or {}
        check("语义校验回读", bool(semantic.get("passed")),
              "failed=" + str([c["name"] for c in semantic.get("checks", [])
                               if not c["passed"]]))
        source = draft.get("sourceInfo") or {}
        check("AI 来源记录", bool(source.get("provider")),
              f"sourceInfo provider={source.get('provider')}")
    passed = all(c["passed"] for c in checks)
    return {"passed": passed, "checks": checks, "report": report, "validatedAt": _now()}


def delivery_files(store, draft):
    root = store.draft_dir(draft['id'])
    files = {'source.blend': root / 'source.blend', 'model.glb': root / 'build/model.glb',
             'model.fbx': root / 'build/model.fbx', 'report.json': root / 'build/report.json',
             'parametric.json': root / 'parametric.json', 'validation.json': root / 'validation.json'}
    if draft['type'] == 'vehicle':
        files['dynamics.json'] = root / 'dynamics.json'
    if (draft.get('sourceInfo') or {}).get('provider') in ('meshy', 'tripo'):
        files['external-source.glb'] = root / 'external/model.glb'
    return files


def build_package(store: ModelingStore, draft: dict, validation: dict) -> Path:
    """Build once from a frozen job. Review and publish never repackage it."""
    root = store.draft_dir(draft['id'])
    if validation.get('passed') is not True:
        raise ModelingError(409, 'Validation did not pass')
    required = ('source.blend', 'build/model.glb', 'build/model.fbx', 'build/report.json')
    for name in required:
        path = root / name
        if not path.is_file() or path.is_symlink() or path.stat().st_size == 0:
            raise ModelingError(409, 'Required delivery member missing: ' + name)
    if draft.get('sourceSha256') != _sha(root / 'source.blend'):
        raise ModelingError(409, 'Source changed after validation; approval invalidated')
    if validation['report'].get('exportReadback', {}).get('passed') is not True:
        raise ModelingError(409, 'GLB/FBX export readback did not pass')
    source = draft.get('sourceInfo') or {}
    external = source.get('provider') in ('meshy', 'tripo')
    declaration = source_declaration(draft.get('sourceDeclaration'))
    declared_external = declaration['mode'] == 'external'
    if declared_external:
        license_info = {'id': declaration['licenseName'], 'source':
            f"制作包 manifest.json 来源声明 SHA-256：{canonical_sha(declaration)}；原件 SHA-256：{draft['sourceSha256']}",
            'verified': True, 'originalAuthor': declaration['author'], 'origin': declaration['origin'],
            'reference': declaration['licenseReference'], 'changes': declaration['changes']}
        source = {**source, 'provider': 'external-blend', 'declaration': declaration,
                  'sourceBlendSha256': draft['sourceSha256']}
    else:
        license_info = draft.get('license') or {
        'id': 'unverified-provider-license' if external else 'user-authored',
        'source': source.get('licenseNote') or ('Author declaration: ' + draft['author'] + '; source SHA-256: ' + draft['sourceSha256']),
        'verified': not external}
    snapshot = None
    if draft['type'] == 'vehicle':
        snapshot = build_snapshot(model_id=draft['modelId'], version=1,
                                  geometry=validation['report']['measuredGeometry'], dynamics=draft.get('dynamics'), frozen_at=_now())
        _atomic_json(root / 'dynamics.json', snapshot)
    _atomic_json(root / 'parametric.json',
                 {key: draft.get(key) for key in ('type', 'params', 'route', 'aiSpec', 'aiPlan', 'sourceInfo', 'dynamics', 'sourceDeclaration')})
    _atomic_json(root / 'validation.json', validation)
    report = validation['report']
    manifest = {'contract': CONTRACT, 'modelId': draft['modelId'], 'draftId': draft['id'], 'version': 1,
                'name': draft['name'], 'type': draft['type'], 'sourceRoute': draft['route'],
                'author': draft['author'], 'createdAt': _now(), 'params': draft['params'],
                'aiSpec': draft.get('aiSpec'), 'aiPlan': draft.get('aiPlan') or [], 'sourceInfo': source,
                'license': license_info, 'units': 'meter', 'forwardAxis': '+X', 'upAxis': '+Z',
                'sourceDeclaration': declaration,
                'blenderVersion': report.get('probedVersion'),
                'dynamicsSnapshot': snapshot,
                'dynamicsBinding': ({'schemaVersion': 'aw-hil.model-dynamics-binding/1',
                                     'modelId': draft['modelId'], 'version': 1,
                                     'snapshotSha256': snapshot['sha256'],
                                     'effectiveness': 'configured_not_applied', 'engineVerified': False} if snapshot else None),
                'engineBlueprintId': None, 'engineVerified': False, 'productionAccepted': False,
                **{key: report.get(key) for key in ('dimensions', 'bounds', 'parts', 'bones', 'animations', 'materials', 'collision', 'collisionBounds', 'collisionGeometry', 'sourceAxes', 'semanticMap')},
                'inputIdentity': draft.get('inputIdentity')}
    files = delivery_files(store, draft)
    manifest['hashes'] = {name: _sha(path) for name, path in files.items()}
    _atomic_json(root / 'manifest.json', manifest)
    files['manifest.json'] = root / 'manifest.json'
    package = root / 'package.zip'
    temp = root / ('package-' + uuid.uuid4().hex + '.tmp')
    try:
        with zipfile.ZipFile(temp, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, path in sorted(files.items()):
                archive.write(path, name)
        temp.replace(package)
    finally:
        temp.unlink(missing_ok=True)
    receipt = {'files': {name: _sha(path) for name, path in files.items()},
               'packageSha256': _sha(package), 'inputIdentity': draft.get('inputIdentity')}
    receipt['deliverySha256'] = canonical_sha(receipt)
    _atomic_json(root / 'delivery.json', receipt)
    return package


def verify_delivery(store, draft):
    root = store.draft_dir(draft['id'])
    try:
        receipt = json.loads((root / 'delivery.json').read_text(encoding='utf-8'))
        claimed = receipt.pop('deliverySha256')
        if canonical_sha(receipt) != claimed:
            raise ValueError('delivery receipt digest')
        receipt['deliverySha256'] = claimed
        files = delivery_files(store, draft)
        files['manifest.json'] = root / 'manifest.json'
        if set(files) != set(receipt['files']):
            raise ValueError('required member set')
        for name, path in files.items():
            if path.is_symlink() or not path.is_file() or _sha(path) != receipt['files'][name]:
                raise ValueError('changed member: ' + name)
        if _sha(root / 'source.blend') != draft['sourceSha256']:
            raise ValueError('source changed')
        package = root / 'package.zip'
        if _sha(package) != receipt['packageSha256']:
            raise ValueError('package digest')
        with zipfile.ZipFile(package) as archive:
            if len(archive.namelist()) != len(files) or set(archive.namelist()) != set(files):
                raise ValueError('package members')
            for name in files:
                if hashlib.sha256(archive.read(name)).hexdigest() != receipt['files'][name]:
                    raise ValueError('package member digest: ' + name)
        return receipt
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        raise ModelingError(409, 'Delivery changed or incomplete; regenerate and review: ' + str(exc)) from exc


def finalize_published_package(store: ModelingStore, draft: dict, version: int, target: Path) -> dict:
    """Compatibility staging helper; NOT an authoritative asset publication."""
    receipt = verify_delivery(store, draft)
    if (draft.get('review') or {}).get('deliverySha256') != receipt['deliverySha256']:
        raise ModelingError(409, 'Approval does not identify this exact delivery')
    manifest = json.loads((store.draft_dir(draft['id']) / 'manifest.json').read_text(encoding='utf-8'))
    if manifest['version'] != version:
        raise ModelingError(409, 'Reviewed version cannot be changed during publication')
    raise ModelingError(409, 'Local publication disabled; use authoritative platform registration')
