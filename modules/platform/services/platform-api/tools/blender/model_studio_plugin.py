# -*- coding: utf-8 -*-
"""AW-HIL 模型工作室 —— Blender 插件面板

Blender 编辑 → 偏好设置 → 插件 → 从磁盘安装本文件（model_studio_plugin.py），
然后在 3D 视图侧栏（N 面板）打开「AW-HIL 模型工作室」。

面板动作：
  * 保存草稿   —— 保存当前 .blend 并回报后端（带 sha256），后端检测外部修改
  * 提交校验   —— 请求后端以 headless 方式重新打开 .blend 并导出校验（后端不采信本地成功状态）
  * 查看校验   —— 拉取最近一次校验报告并展示逐项结果
  * 返回平台   —— 浏览器打开模型工作室页面

项目编号与平台地址：环境变量 AW_HIL_STUDIO_PROJECT_ID / AW_HIL_MODEL_STUDIO_URL，
或在面板里直接填写。
"""
import hashlib
import json
import os
import urllib.error
import urllib.request
import uuid

bl_info = {
    "name": "AW-HIL 模型工作室",
    "author": "AW-HIL",
    "version": (1, 0, 0),
    "blender": (4, 5, 0),
    "location": "3D 视图侧栏 > AW-HIL 模型工作室",
    "description": "保存草稿 / 提交校验 / 查看校验结果 / 返回平台",
    "category": "Development",
}

import bpy
from bpy.props import StringProperty
from bpy.types import Operator, Panel, PropertyGroup, Scene


def _base() -> str:
    return (os.environ.get("AW_HIL_MODEL_STUDIO_URL") or "http://127.0.0.1:8000").rstrip("/")


def _project() -> str:
    scene = bpy.context.scene
    return (scene.aw_studio_project or os.environ.get("AW_HIL_STUDIO_PROJECT_ID", "")).strip()


def _call(method: str, path: str, body: dict | None = None):
    url = _base() + "/api/v1/model-studio" + path
    data = json.dumps(body or {}).encode("utf-8")
    req = urllib.request.Request(url, data=data if method in ("POST", "PATCH", "PUT") else None, method=method)
    req.add_header("Content-Type", "application/json")
    if method != "GET":
        req.add_header("Idempotency-Key", "blender-" + uuid.uuid4().hex)
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"detail": raw[:400]}


def _save_draft(context):
    project = _project()
    if not project:
        return "请先填写模型项目编号（AW_HIL_STUDIO_PROJECT_ID）"
    bpy.ops.wm.save_mainfile()
    path = bpy.data.filepath
    sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
    status, resp = _call("POST", "/projects/%s/blender/draft" % project,
                         {"blendSha256": sha, "author": "blender-plugin"})
    if status != 200:
        return "保存草稿失败（%s）：%s" % (status, resp.get("detail") or resp)
    context.scene.aw_studio_revision = int(resp.get("revision") or 0)
    return "草稿已保存并回报后端：revision=%s draftRevision=%s sha256=%s" % (
        resp.get("revision"), resp.get("draftRevision"), (resp.get("blendSha256") or "")[:12])


def _submit(context):
    project = _project()
    if not project:
        return "请先填写模型项目编号"
    status, info = _call("GET", "/projects/%s" % project)
    if status != 200:
        return "读取项目失败（%s）：%s" % (status, info.get("detail") or info)
    rev = int((info.get("project") or {}).get("revision") or info.get("revision") or 0)
    status, resp = _call("POST", "/projects/%s/submit" % project, {"expectedRevision": rev})
    if status != 200:
        return "提交校验失败（%s）：%s" % (status, resp.get("detail") or resp)
    context.scene.aw_studio_revision = int((resp.get("project") or {}).get("revision") or 0)
    project_state = (resp.get("project") or {}).get("state")
    report = resp.get("report") or {}
    return "已提交：状态=%s，校验=%s，硬门禁失败=%s" % (
        project_state, "通过" if report.get("passed") else "未通过", "、".join(report.get("hardFailed") or []) or "无")


def _report_text(context):
    project = _project()
    if not project:
        return "请先填写模型项目编号"
    status, report = _call("GET", "/projects/%s/validation" % project)
    if status != 200:
        return "尚无校验报告（%s）" % status
    lines = ["校验 %s（%s）" % ("通过" if report.get("passed") else "未通过", report.get("reportId", ""))]
    for item in report.get("items", []):
        mark = {"pass": "✅", "fail": "❌", "warn": "⚠️"}.get(item.get("status"), "?")
        lines.append("%s %s：%s" % (mark, item.get("label"), item.get("message", "")[:60]))
    text = "\n".join(lines)
    print(text)
    try:
        if bpy.data.texts.get("AW_STUDIO_REPORT") is None:
            bpy.data.texts.new("AW_STUDIO_REPORT")
        block = bpy.data.texts["AW_STUDIO_REPORT"]
        block.clear()
        block.write(text)
    except Exception:
        pass
    return "校验报告已刷新（详见文本块 AW_STUDIO_REPORT / 控制台）"


class AWSTUDIO_OT_save(Operator):
    bl_idname = "awstudio.save_draft"
    bl_label = "保存草稿"
    bl_description = "保存当前 .blend 并回报平台（含文件哈希）"

    def execute(self, context):
        msg = _save_draft(context)
        self.report({"INFO" if "失败" not in msg else "ERROR"}, msg)
        return {"FINISHED"}


class AWSTUDIO_OT_submit(Operator):
    bl_idname = "awstudio.submit"
    bl_label = "提交校验"
    bl_description = "请求平台以 headless 方式重新打开 .blend 并执行自动校验"

    def execute(self, context):
        msg = _submit(context)
        self.report({"INFO" if "失败" not in msg else "ERROR"}, msg)
        return {"FINISHED"}


class AWSTUDIO_OT_report(Operator):
    bl_idname = "awstudio.view_report"
    bl_label = "查看校验结果"
    bl_description = "拉取最近一次校验报告"

    def execute(self, context):
        msg = _report_text(context)
        self.report({"INFO" if "失败" not in msg else "ERROR"}, msg)
        return {"FINISHED"}


class AWSTUDIO_OT_platform(Operator):
    bl_idname = "awstudio.open_platform"
    bl_label = "返回平台"
    bl_description = "在浏览器打开模型工作室页面"

    def execute(self, context):
        import webbrowser
        webbrowser.open(_base() + "/model-studio?project=" + _project())
        return {"FINISHED"}


class AWSTUDIO_PT_panel(Panel):
    bl_label = "AW-HIL 模型工作室"
    bl_idname = "AWSTUDIO_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AW-HIL"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        col = layout.column(align=True)
        col.prop(scene, "aw_studio_project")
        col.label(text="平台：%s" % _base())
        col.label(text="模型类型：%s" % (scene.get("aw_template_type") or "未标记"))
        col.operator("awstudio.save_draft", icon="FILE_TICK")
        col.operator("awstudio.submit", icon="CHECKMARK")
        col.operator("awstudio.view_report", icon="TEXT")
        col.operator("awstudio.open_platform", icon="URL")


def register():
    Scene.aw_studio_project = StringProperty(name="模型项目编号", default="")
    Scene.aw_studio_revision = bpy.props.IntProperty(name="当前 revision", default=0)
    bpy.utils.register_class(AWSTUDIO_OT_save)
    bpy.utils.register_class(AWSTUDIO_OT_submit)
    bpy.utils.register_class(AWSTUDIO_OT_report)
    bpy.utils.register_class(AWSTUDIO_OT_platform)
    bpy.utils.register_class(AWSTUDIO_PT_panel)


def unregister():
    bpy.utils.unregister_class(AWSTUDIO_PT_panel)
    bpy.utils.unregister_class(AWSTUDIO_OT_platform)
    bpy.utils.unregister_class(AWSTUDIO_OT_report)
    bpy.utils.unregister_class(AWSTUDIO_OT_submit)
    bpy.utils.unregister_class(AWSTUDIO_OT_save)


if __name__ == "__main__":
    register()
