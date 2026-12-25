"""Writer-side conditional updates for the versioned authoring envelope."""
from __future__ import annotations

from modules.platform.modules.scenarios.api.ports import authoring_document_v1 as _port_scenarios_authoring_document_v1
read_document = _port_scenarios_authoring_document_v1.read_document


def is_authored(snapshot):
    if not isinstance(snapshot, dict):
        return False
    metadata = (snapshot or {}).get("metadata") or {}
    if not isinstance(metadata, dict):
        raise ValueError("制作场景元数据必须是对象")
    return metadata.get("source") == "scene-editor-document/1" or "authoringDocument" in metadata


def require_authoring_match(snapshot, if_match):
    """Called in the no-await mutation section of the platform single writer."""
    if not is_authored(snapshot):
        return
    read_document(snapshot)
    digest = snapshot["metadata"]["authoringDocument"]["sha256"]
    if if_match is None:
        raise ValueError("428:制作场景写入必须携带 If-Match 基线摘要")
    if if_match != f'"{digest}"':
        raise ValueError("412:制作场景已变化，请重新加载后再编辑")


def check_authoring_fields(snapshot, fields):
    if not is_authored(snapshot):
        return
    document = read_document(snapshot)
    for field, expected in (("name", document.name), ("map", snapshot["map"]),
                            ("environment", snapshot["environment"]), ("engine", "CARLA")):
        value = fields.get(field)
        if value is None:
            continue
        if isinstance(value, dict):
            required = "mapId" if field == "map" else "weather"
            valid = required in value and all(expected.get(k) == v for k, v in value.items())
        else:
            valid = value == expected
        if not valid:
            raise ValueError(f"{field} 与制作文档不一致，须通过制作契约修改")


def authoring_fields(snapshot):
    document = read_document(snapshot)
    return {"name": document.name, "map": snapshot["map"],
            "environment": snapshot["environment"], "engine": "CARLA"}


def require_explicit_author(request):
    if request is None or not request.headers.get("x-aw-user"):
        from fastapi import HTTPException
        raise HTTPException(401, "制作场景写入必须携带经入口核验的用户身份")
