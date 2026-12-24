"""AWHIL modeling panel inside Blender.

Loaded by the workbench launch command: blender <draft.blend> --python awhil_modeling_addon.py
Environment: AWHIL_MODELING_API (scene-editor base URL), AWHIL_MODELING_DRAFT (draft id),
AWHIL_MODELING_USER (platform user), AWHIL_MODELING_PLATFORM (workbench URL),
AWHIL_MODELING_TOKEN (required bearer token), AWHIL_MODELING_REVISION (required expected
draft revision, sent as X-Expected-Revision on upload and refreshed from upload receipts).

Save and submit both really upload the .blend first (PUT .../source-blend with
x-asset-sha256). Submit only runs after a successful upload. Any failure is
reported as an error and cancels the operator; success is never faked.
"""
import hashlib, importlib.util, json, os, urllib.error, urllib.request, uuid, webbrowser
import bpy


def _confirm_gui_ready():
    """Called by Blender's UI event loop, after file load and panel registration."""
    path, nonce = os.environ.get('AWHIL_MODELING_READY_FILE'), os.environ.get('AWHIL_MODELING_READY_NONCE')
    if not path or not nonce:
        return None
    windows = list(bpy.context.window_manager.windows)
    if not windows or not any(area.type == 'VIEW_3D' for window in windows for area in window.screen.areas):
        return .1
    from pathlib import Path
    target = Path(path)
    temporary = target.with_suffix('.tmp')
    temporary.write_text(json.dumps({'pid': os.getpid(), 'windowCount': len(windows),
        'blenderVersion': bpy.app.version_string,
        'nonceSha256': hashlib.sha256(nonce.encode()).hexdigest()}), encoding='utf-8')
    temporary.replace(target)
    return None

bl_info = {"name": "AWHIL 建模工作台", "version": (1, 1, 0), "blender": (4, 2, 0),
           "category": "3D View", "description": "保存草稿并上传、提交校验、查看结果、返回平台"}

def _env(key):
    return os.environ.get(key, "").strip()

def _sha_bytes(data):
    return hashlib.sha256(data).hexdigest()

def _platform():
    """(api, draft, user) or raise with the exact missing piece."""
    api, draft, user = _env("AWHIL_MODELING_API"), _env("AWHIL_MODELING_DRAFT"), _env("AWHIL_MODELING_USER")
    missing = [name for name, value in
               (("AWHIL_MODELING_API", api), ("AWHIL_MODELING_DRAFT", draft), ("AWHIL_MODELING_USER", user))
               if not value]
    if missing:
        raise RuntimeError("未连接平台（缺少 " + "、".join(missing) + "），未上传")
    return api.rstrip("/"), draft, user

def _headers(user, extra=None):
    headers = {"X-AW-User": user}
    token = _env("AWHIL_MODELING_TOKEN")
    if not token:
        raise RuntimeError('平台凭据缺失，请从已登录工作台重新打开 Blender')
    headers["Authorization"] = f"Bearer {token}"
    if extra:
        headers.update(extra)
    return headers

def _request_json(request, what, timeout=300):
    """Run request; require HTTP success and envelope code 0. Raise RuntimeError otherwise."""
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, raw = response.status, response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise RuntimeError(f'{what}失败：平台回执超过 1 MiB')
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("message") or ""
        except Exception:
            pass
        raise RuntimeError(f"{what}失败 HTTP {exc.code}" + (f"：{detail}" if detail else "")) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(f"{what}失败：{getattr(exc, 'reason', exc)}") from exc
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"{what}失败：平台回执不是 JSON") from exc
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise RuntimeError(f"{what}失败：{payload.get('message') if isinstance(payload, dict) else '平台回执无效'}")
    return status, payload.get("data") or {}

def _upload_source_blend(context):
    """PUT the saved .blend to the platform. Returns (sha256, byte count, receipt draft)."""
    api, draft, user = _platform()
    path = bpy.data.filepath
    if not path or not os.path.isfile(path):
        raise RuntimeError("草稿尚未绑定 .blend 文件，请从平台工作台打开，未上传")
    with open(path, "rb") as stream:
        data = stream.read(64 * 1024 * 1024 + 1)
    if len(data) > 64 * 1024 * 1024:
        raise RuntimeError('.blend 超过 64 MiB，未上传')
    if not data:
        raise RuntimeError(".blend 文件为空，未上传")
    digest = _sha_bytes(data)
    headers = _headers(user, {"Content-Type": "application/octet-stream",
                               "x-asset-sha256": digest})
    revision = _env("AWHIL_MODELING_REVISION")
    if not revision.isdigit():
        raise RuntimeError('缺少平台修订号，未上传，不能无条件覆盖源文件')
    headers["X-Expected-Revision"] = revision
    request = urllib.request.Request(
        f"{api}/api/v1/scene-editor/modeling/drafts/{draft}/source-blend",
        data=data, method="PUT", headers=headers)
    _status, receipt = _request_json(request, "上传 .blend")
    returned_sha = receipt.get("sourceSha256") if isinstance(receipt, dict) else None
    if returned_sha != digest or not isinstance(receipt.get('revision'), int):
        raise RuntimeError(f"上传回执哈希不一致：本地 {digest}，平台 {returned_sha}")
    if isinstance(receipt, dict) and isinstance(receipt.get("revision"), int):
        os.environ["AWHIL_MODELING_REVISION"] = str(receipt["revision"])
        context.scene['awhil_revision'] = receipt["revision"]
    context.scene['awhil_saved_sha256'] = digest
    context.scene['awhil_uploaded_sha256'] = digest
    return digest, len(data), receipt

def _save_and_upload(context):
    if not bpy.data.filepath:
        raise RuntimeError("草稿尚未绑定文件，请从平台工作台打开")
    bpy.ops.wm.save_mainfile()
    return _upload_source_blend(context)

class AWHIL_OT_save(bpy.types.Operator):
    bl_idname = "awhil.save_draft"; bl_label = "保存草稿并上传"
    def execute(self, context):
        try:
            digest, size, _receipt = _save_and_upload(context)
        except Exception as exc:  # surface, never fake success
            self.report({'ERROR'}, f"保存/上传失败：{exc}（本地 .blend 已尝试保存，平台未确认）")
            return {'CANCELLED'}
        self.report({'INFO'}, f"草稿已保存并上传平台（{size} 字节，SHA-256 {digest[:12]}…）")
        return {'FINISHED'}

class AWHIL_OT_submit(bpy.types.Operator):
    bl_idname = "awhil.submit_validation"; bl_label = "提交校验"
    def execute(self, context):
        try:
            pending = context.scene.get('awhil_pending_submit')
            if pending:
                api, draft, user = _platform()
                query = urllib.request.Request(
                    f'{api}/api/v1/scene-editor/modeling/operations/{pending}', headers=_headers(user))
                _status, outcome = _request_json(query, '核对原提交')
                if outcome.get('status') not in ('SUCCEEDED', 'FAILED'):
                    raise RuntimeError('原提交仍未决，请在平台查看同一作业，禁止重复提交')
                del context.scene['awhil_pending_submit']
                if outcome.get('status') == 'SUCCEEDED':
                    self.report({'INFO'}, '原提交已完成，请在平台查看同一作业')
                    return {'FINISHED'}
                raise RuntimeError('原提交已失败，请在平台查看错误后再操作')
            digest, _size, uploaded = _save_and_upload(context)
            api, draft, user = _platform()
            key = f'{draft}-{uuid.uuid4().hex}'
            context.scene['awhil_pending_submit'] = key
            request = urllib.request.Request(
                f"{api}/api/v1/scene-editor/modeling/drafts/{draft}/submit",
                data=json.dumps({'expectedRevision': uploaded['revision'], 'sourceSha256': digest}).encode(), method="POST",
                headers=_headers(user, {"Content-Type": "application/json",
                                        "Idempotency-Key": key}))
            _status, receipt = _request_json(request, "提交校验")
        except Exception as exc:  # surface, never fake success
            self.report({'ERROR'}, f"提交校验失败：{exc}")
            return {'CANCELLED'}
        status = receipt.get("status", "unknown") if isinstance(receipt, dict) else "unknown"
        if isinstance(receipt, dict) and isinstance(receipt.get("revision"), int):
            os.environ["AWHIL_MODELING_REVISION"] = str(receipt["revision"])
            context.scene['awhil_revision'] = receipt["revision"]
        if status not in ('submitted', 'validating'):
            context.scene.pop('awhil_pending_submit', None)
        self.report({'INFO'}, f"已上传 .blend，平台作业状态：{status}，请在平台查看最终校验")
        return {'FINISHED'}

class AWHIL_OT_add_reference(bpy.types.Operator):
    bl_idname = "awhil.add_reference_guide"; bl_label = "添加辅助参考（可选）"
    bl_description = "主动添加骨骼/轮位/灯位/碰撞参考；不是模型，校验与导出会排除"
    def execute(self, context):
        kind = context.scene.get('awhil_model_type') or os.environ.get('AWHIL_MODELING_TYPE', '')
        if kind not in ('person', 'vehicle', 'traffic-light', 'building', 'obstacle'):
            self.report({'ERROR'}, "未知模型类型，不能添加辅助参考")
            return {'CANCELLED'}
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'modeling.py')
        spec = importlib.util.spec_from_file_location('awhil_modeling_guide', script)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        added = module.add_reference_guide(kind)
        context.scene['awhil_reference_guide'] = True
        self.report({'INFO'}, "已添加辅助参考（非模型，校验与导出排除）" if added else "辅助参考已存在")
        return {'FINISHED'}

class AWHIL_OT_result(bpy.types.Operator):
    bl_idname = "awhil.view_result"; bl_label = "查看校验结果"
    def execute(self, context):
        api = _env("AWHIL_MODELING_API")
        platform = _env("AWHIL_MODELING_PLATFORM") or (api.rstrip("/") + "/modeling" if api else "")
        if platform:
            webbrowser.open(platform)
            return {'FINISHED'}
        self.report({'ERROR'}, "未配置平台地址")
        return {'CANCELLED'}

class AWHIL_OT_return(bpy.types.Operator):
    bl_idname = "awhil.return_platform"; bl_label = "返回平台"
    def execute(self, context):
        return bpy.ops.awhil.view_result()

class AWHIL_PT_panel(bpy.types.Panel):
    bl_label = "AWHIL 建模工作台"; bl_idname = "AWHIL_PT_panel"
    bl_space_type = 'VIEW_3D'; bl_region_type = 'UI'; bl_category = "AWHIL建模"
    def draw(self, context):
        layout = self.layout
        scene = context.scene
        layout.label(text=f"模型：{scene.get('awhil_model_name', '未命名')}（{scene.get('awhil_model_type', '-')}）")
        layout.label(text="纯空白从0建模 · 无模板")
        layout.label(text="单位 米 · 前向 +X · 上 +Z · 原点落地")
        draft = _env("AWHIL_MODELING_DRAFT")
        layout.label(text=f"草稿：{draft or '未连接平台'}"
                          + (f" · 修订 {_env('AWHIL_MODELING_REVISION')}" if _env("AWHIL_MODELING_REVISION") else ""))
        uploaded = scene.get('awhil_uploaded_sha256')
        layout.label(text=f"已上传 SHA-256：{str(uploaded)[:12]}…" if uploaded else "尚未上传到平台")
        layout.operator("awhil.save_draft", icon='FILE_TICK')
        layout.operator("awhil.add_reference_guide", icon='OUTLINER_OB_ARMATURE')
        layout.operator("awhil.submit_validation", icon='CHECKMARK')
        layout.operator("awhil.view_result", icon='VIEWZOOM')
        layout.operator("awhil.return_platform", icon='HOME')

CLASSES = (AWHIL_OT_save, AWHIL_OT_add_reference, AWHIL_OT_submit, AWHIL_OT_result, AWHIL_OT_return, AWHIL_PT_panel)

def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    if os.environ.get('AWHIL_MODELING_READY_FILE') and not bpy.app.background:
        bpy.app.timers.register(_confirm_gui_ready, first_interval=0.1)

def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

if __name__ == "__main__":
    register()
