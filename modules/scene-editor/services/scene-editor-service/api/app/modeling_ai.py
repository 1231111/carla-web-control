"""AI modeling providers: local semantic agent + external Meshy/Tripo.

local-agent is a deterministic local planner: it reads the prompt, adjusts the
engineering parameters inside their validated ranges and emits a recorded plan
of semantic Blender API steps (see tools/blender/modeling.py). It is not an
external generative model and is never presented as one.

meshy/tripo call the official text-to-3D APIs only when MESHY_API_KEY /
TRIPO_API_KEY is configured in the environment; without a key they fail with
an explicit 501 instead of faking a generated model. Keys are sent only in the
Authorization header: never logged, never stored in drafts/manifests, and
scrubbed from error messages. Signed download URLs are not persisted either.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import threading
import urllib.error
import urllib.request
from pathlib import Path

PROVIDERS = ("local-agent", "meshy", "tripo")
PROVIDER_ENV = {"meshy": "MESHY_API_KEY", "tripo": "TRIPO_API_KEY"}
PROVIDER_LABEL = {"local-agent": "本地智能体（语义 API 规划）",
                  "meshy": "Meshy", "tripo": "Tripo"}
MAX_GLB_BYTES = 64 * 1024 * 1024
_CALL = threading.local()


def _check_cancel():
    event = getattr(_CALL, 'cancel', None)
    if event is not None and event.is_set():
        raise AiError(409, '本地生成作业已取消；外部已受理任务仍须按provider记录核对')


class AiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def validate_ai_spec(raw) -> dict:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise AiError(422, "aiSpec 须为对象 {prompt, provider}")
    unknown = set(raw) - {"prompt", "provider"}
    if unknown:
        raise AiError(422, f"aiSpec 不支持字段 {sorted(unknown)}")
    prompt = raw.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt.strip()) > 1000:
        raise AiError(422, "AI 建模提示词 prompt 须为 1–1000 字")
    provider = raw.get("provider") or "local-agent"
    if provider not in PROVIDERS:
        raise AiError(422, "AI provider 只支持 local-agent/meshy/tripo")
    return {"prompt": prompt.strip(), "provider": provider}


def provider_status() -> dict:
    """Availability only; key values are never exposed."""
    status = {"local-agent": {"label": PROVIDER_LABEL["local-agent"], "available": True,
                              "detail": "本地规划语义 API 步骤并在 Blender 中生成、校验、自动修复"}}
    for provider, env_name in PROVIDER_ENV.items():
        configured = bool(os.environ.get(env_name, "").strip())
        status[provider] = {
            "label": PROVIDER_LABEL[provider], "available": configured,
            "envVar": env_name,
            "detail": (f"{env_name} 已配置，提交时调用官方 API 生成 GLB 后做 Blender 工程化"
                       if configured else
                       f"未配置 {env_name}，提交将明确返回 501，不会冒充已生成")}
    return status


# ---------------------------------------------------------------- local planner
_COLORS = {"红色": "#b91c1c", "红": "#b91c1c", "蓝色": "#2563eb", "蓝": "#2563eb",
           "白色": "#f3f4f6", "白": "#f3f4f6", "黑色": "#111827", "黑": "#111827",
           "灰色": "#8a8f98", "灰": "#8a8f98", "黄色": "#eab308", "黄": "#eab308",
           "绿色": "#16a34a", "绿": "#16a34a", "橙色": "#ea580c", "橙": "#ea580c",
           "red": "#b91c1c", "blue": "#2563eb", "white": "#f3f4f6", "black": "#111827",
           "gray": "#8a8f98", "grey": "#8a8f98", "yellow": "#eab308",
           "green": "#16a34a", "orange": "#ea580c"}
_NUMBER = r"(\d+(?:\.\d+)?)\s*(?:米|m\b)?"


def _prompt_number(prompt: str, labels: tuple[str, ...]):
    for label in labels:
        match = re.search(re.escape(label) + r"\s*[:：]?\s*" + _NUMBER, prompt, re.IGNORECASE)
        if match:
            return float(match.group(1))
    return None


def plan_local(kind: str, params: dict, prompt: str) -> tuple[dict, list[dict], list[str]]:
    """Adjust params from the prompt (recorded notes) and emit the semantic plan.
    Range validation happens in the caller; out-of-range prompt values are
    rejected there, never silently clamped."""
    params = dict(params)
    notes: list[str] = []
    text = prompt.lower()

    def set_param(key, value, why):
        if params.get(key) != value:
            params[key] = value
            notes.append(f"{why}：{key}={value}")

    if "color" in params:
        for word, color in _COLORS.items():
            if word in text:
                set_param("color", color, f"提示词颜色「{word}」")
                break
    if kind == "vehicle":
        if "suv" in text or "越野" in text:
            for key, value in (("length", 4.8), ("width", 1.95), ("height", 1.72),
                               ("wheelbase", 2.85), ("track", 1.65), ("wheelRadius", 0.36)):
                set_param(key, value, "提示词车型 SUV")
        elif "皮卡" in text or "pickup" in text:
            for key, value in (("length", 5.3), ("width", 2.0), ("height", 1.9),
                               ("wheelbase", 3.2), ("track", 1.7), ("wheelRadius", 0.38)):
                set_param(key, value, "提示词车型皮卡")
        elif "轿车" in text or "sedan" in text:
            for key, value in (("length", 4.7), ("width", 1.86), ("height", 1.48),
                               ("wheelbase", 2.8), ("track", 1.6)):
                set_param(key, value, "提示词车型轿车")
        for key, labels in (("length", ("车长", "长度", "长")),
                            ("width", ("车宽", "宽度", "宽")),
                            ("height", ("车高", "高度", "高")),
                            ("wheelbase", ("轴距",)),
                            ("track", ("轮距",)),
                            ("wheelRadius", ("轮半径", "轮胎半径"))):
            value = _prompt_number(prompt, labels)
            if value is not None:
                set_param(key, value, f"提示词尺寸「{labels[0]}」")
    elif kind == "person":
        if any(w in text for w in ("跑", "run", "running")):
            set_param("animation", "run", "提示词动作跑")
        elif any(w in text for w in ("站立", "站着", "stand", "standing")):
            set_param("animation", "stand", "提示词动作站立")
        elif any(w in text for w in ("走", "walk", "walking")):
            set_param("animation", "walk", "提示词动作行走")
        height = _prompt_number(prompt, ("身高", "高度", "高"))
        if height is not None:
            set_param("height", height, "提示词身高")
        elif "高个" in text:
            set_param("height", 1.85, "提示词高个")
        elif "矮" in text:
            set_param("height", 1.6, "提示词矮个")
    elif kind == "traffic-light":
        if any(w in text for w in ("三灯头", "三个灯头", "3个灯头")):
            set_param("headCount", 3, "提示词三灯头")
        elif any(w in text for w in ("双灯头", "两个灯头", "2个灯头")):
            set_param("headCount", 2, "提示词双灯头")
        pole = _prompt_number(prompt, ("灯杆高度", "杆高", "高度", "高"))
        if pole is not None:
            set_param("poleHeight", pole, "提示词灯杆高度")
        arm = _prompt_number(prompt, ("横臂", "臂长"))
        if arm is not None:
            set_param("armLength", arm, "提示词横臂长度")
    elif kind in ("building", "obstacle"):
        for key, labels in (("length", ("长度", "长")), ("width", ("宽度", "宽")),
                            ("height", ("高度", "高"))):
            value = _prompt_number(prompt, labels)
            if value is not None:
                set_param(key, value, f"提示词尺寸「{labels[0]}」")
        if kind == "building":
            floors = re.search(r"(\d+)\s*层", prompt)
            if floors:
                set_param("floors", int(floors.group(1)), "提示词层数")
    return params, _semantic_steps(kind, params, external=False), notes


def plan_external(kind: str, params: dict) -> list[dict]:
    return _semantic_steps(kind, params, external=True)


def _step(op, detail, args=None):
    return {"op": op, "args": args or {}, "detail": detail, "status": "planned"}


def _semantic_steps(kind: str, p: dict, external: bool) -> list[dict]:
    steps = []
    if external:
        steps.append(_step("import_external", "导入外部 provider GLB，去除相机/灯光，落地对齐"))
        steps.append(_step("inspect_external", "工程化前 inspect：网格/尺寸/骨骼/材质回读"))
    else:
        steps.append(_step("build_base", "按规划参数生成基础部件（语义 API 构建）"))
    if kind == "vehicle":
        steps += [
            _step("set_vehicle_dimensions", "精确设置车长/车宽/车高包络",
                  {"length": p["length"], "width": p["width"], "height": p["height"]}),
            _step("separate_wheels", "分离四轮部件并精确放置轮心",
                  {"wheelbase": p["wheelbase"], "track": p["track"],
                   "radius": p["wheelRadius"], "width": p["wheelWidth"]}),
            _step("set_wheelbase", "轴距精确对齐", {"wheelbase": p["wheelbase"]}),
            _step("set_track", "轮距精确对齐", {"track": p["track"]}),
        ]
    elif kind == "person":
        if external:
            steps.append(_step("set_person_height", "外部网格等比缩放到目标身高并落地",
                               {"height": p["height"]}))
        steps += [
            _step("create_pedestrian_skeleton", "创建/对齐行人骨骼精确坐标",
                  {"height": p["height"]}),
            _step("add_animation", f"添加 {p.get('animation', 'walk')} 动画关键帧",
                  {"name": p.get("animation", "walk")}),
        ]
    elif kind == "traffic-light":
        steps.append(_step("separate_traffic_lights", "分离红/黄/绿灯面并精确放置于 +X 面",
                           {"poleHeight": p["poleHeight"], "armLength": p["armLength"],
                            "headCount": p.get("headCount", 1),
                            "lampRadius": p.get("lampRadius", 0.14)}))
    elif external:
        steps.append(_step("set_dimensions", "外部网格缩放到目标长/宽/高并落地",
                           {"length": p["length"], "width": p["width"], "height": p["height"]}))
    steps.append(_step("add_collision", "生成精确碰撞体"))
    steps.append(_step("validate_model", "语义校验回读；可修复项自动修复后复验"))
    return steps


# ---------------------------------------------------------------- external APIs
def _scrub(text: str, key: str) -> str:
    return text.replace(key, "***") if key else text


def _request_json(url: str, key: str, payload: dict | None = None,
                  timeout: float = 60.0) -> dict:
    _check_cancel()
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url, data=data, method="POST" if payload is not None else "GET",
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=min(timeout, 15)) as response:
            raw = response.read(1024 * 1024 + 1)
            _check_cancel()
            if len(raw) > 1024 * 1024:
                raise AiError(502, '外部生成回执超限')
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        raise AiError(502, _scrub(f"外部 provider 请求失败 HTTP {exc.code}：{detail}", key)) from exc
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise AiError(502, _scrub(f"外部 provider 请求失败：{exc.__class__.__name__}", key)) from exc


def _download_glb(url: str, dest: Path, key: str) -> dict:
    _check_cancel()
    if not url.startswith("https://"):
        raise AiError(502, "外部 provider 返回的 GLB 地址不是 HTTPS，已拒绝下载")
    request = urllib.request.Request(url, headers={"User-Agent": "aw-hil-modeling/1"})
    digest, total = hashlib.sha256(), 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".glb.download")
    try:
        with urllib.request.urlopen(request, timeout=15) as response, tmp.open("wb") as stream:
            while True:
                _check_cancel()
                chunk = response.read(1 << 20)
                _check_cancel()
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_GLB_BYTES:
                    raise AiError(502, "外部 provider GLB 超过 64 MiB，已拒绝")
                digest.update(chunk)
                stream.write(chunk)
    except AiError:
        tmp.unlink(missing_ok=True)
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        tmp.unlink(missing_ok=True)
        raise AiError(502, _scrub(f"外部 provider GLB 下载失败：{exc.__class__.__name__}", key)) from exc
    with tmp.open("rb") as stream:
        magic = stream.read(4)
    if magic != b"glTF":
        tmp.unlink(missing_ok=True)
        raise AiError(502, "外部 provider 下载内容不是 GLB（glTF 魔数不符），已拒绝")
    tmp.replace(dest)
    return {"downloadedBytes": total, "sha256": digest.hexdigest()}


def _poll(deadline: float, interval: float):
    _check_cancel()
    if time.time() > deadline:
        raise AiError(504, "外部 provider 生成超时，未确认模型已生成")
    event = getattr(_CALL, 'cancel', None)
    if event is not None:
        event.wait(max(0.0, interval))
        _check_cancel()
    else:
        time.sleep(max(0.0, interval))


def _fetch_meshy(prompt: str, key: str, dest: Path, deadline: float, interval: float) -> dict:
    base = "https://api.meshy.ai/openapi/v2/text-to-3d"
    preview = _request_json(base, key, {"mode": "preview", "prompt": prompt,
                                        "target_formats": ["glb"]})
    preview_id = preview.get("result")
    if not preview_id:
        raise AiError(502, "Meshy 未返回 preview 任务编号")
    task = _wait_meshy(base, preview_id, key, deadline, interval)
    refine = _request_json(base, key, {"mode": "refine", "preview_task_id": preview_id,
                                       "target_formats": ["glb"]})
    refine_id = refine.get("result")
    if not refine_id:
        raise AiError(502, 'Meshy 未返回 refine 任务编号，不能用预览替代最终模型')
    task = _wait_meshy(base, refine_id, key, deadline, interval)
    glb_url = (task.get("model_urls") or {}).get("glb")
    if not glb_url:
        raise AiError(502, "Meshy 任务完成但未返回 GLB 地址")
    downloaded = _download_glb(glb_url, dest, key)
    return {"taskId": refine_id or preview_id, "previewTaskId": preview_id, **downloaded}


def _wait_meshy(base, task_id, key, deadline, interval) -> dict:
    while True:
        task = _request_json(f"{base}/{task_id}", key)
        status = task.get("status")
        if status == "SUCCEEDED":
            return task
        if status in ("FAILED", "CANCELED"):
            message = ((task.get("task_error") or {}).get("message") or status)
            raise AiError(502, _scrub(f"Meshy 生成失败：{message}", key))
        _poll(deadline, interval)


def _fetch_tripo(prompt: str, key: str, dest: Path, deadline: float, interval: float) -> dict:
    base = "https://api.tripo3d.ai/v2/openapi/task"
    created = _request_json(base, key, {"type": "text_to_model", "prompt": prompt,
                                        "texture": True, "pbr": True})
    task_id = (created.get("data") or {}).get("task_id")
    if not task_id:
        raise AiError(502, "Tripo 未返回任务编号")
    while True:
        payload = _request_json(f"{base}/{task_id}", key)
        data = payload.get("data") or {}
        status = data.get("status")
        if status == "success":
            output = data.get("output") or {}
            glb_url = output.get("pbr_model") or output.get("model") or output.get("base_model")
            if not glb_url:
                raise AiError(502, "Tripo 任务完成但未返回 GLB 地址")
            downloaded = _download_glb(glb_url, dest, key)
            return {"taskId": task_id, **downloaded}
        if status in ("failed", "banned", "expired", "cancelled"):
            raise AiError(502, f"Tripo 生成失败：{status}")
        _poll(deadline, interval)


def fetch_external_glb(provider: str, prompt: str, dest: Path, *, cancel_event=None) -> dict:
    """Generate via the official provider API and download the GLB to dest.
    Returns sourceInfo (no key, no signed URL). Raises AiError(501) unconfigured."""
    _CALL.cancel = cancel_event
    _check_cancel()
    env_name = PROVIDER_ENV.get(provider)
    if env_name is None:
        raise AiError(422, f"provider {provider} 不是外部生成服务")
    key = os.environ.get(env_name, "").strip()
    if not key:
        raise AiError(501, f"{PROVIDER_LABEL[provider]} 未配置：缺少环境变量 {env_name}，"
                           "未调用外部生成，未冒充已生成模型")
    timeout = float(os.environ.get("SCENE_EDITOR_MODELING_AI_TIMEOUT_SECONDS", "900"))
    interval = float(os.environ.get("SCENE_EDITOR_MODELING_AI_POLL_SECONDS", "5"))
    deadline = time.time() + timeout
    if provider == "meshy":
        result = _fetch_meshy(prompt, key, dest, deadline, interval)
    else:
        result = _fetch_tripo(prompt, key, dest, deadline, interval)
    return {"provider": provider, "providerLabel": PROVIDER_LABEL[provider],
            "prompt": prompt, "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "licenseNote": "外部 provider 生成资产，使用前须核对该 provider 条款与授权",
            **result}
