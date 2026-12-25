"""Read local tool locations without embedding machine paths in release artifacts."""
from __future__ import annotations

import json
import os
from pathlib import Path
from .local_paths import machine_file

KEYS = frozenset(("SCENE_EDITOR_BLENDER", "SCENE_EDITOR_ROADGEN_HOME", "ESMINI_BIN",
                  "SCENE_EDITOR_AUTHORING_ESMINI_BIN"))


def configure_tools():
    configured = os.environ.get("SCENE_EDITOR_TOOL_CONFIG")
    path = Path(configured) if configured else machine_file(".local-tools.json")
    if not path.is_file():
        if configured:
            raise ValueError("SCENE_EDITOR_TOOL_CONFIG 指定的配置文件不存在")
        return
    if path.is_symlink() or path.stat().st_size > 8192:
        raise ValueError("本机工具配置不能为链接或超过 8 KiB")
    data = json.loads(path.read_text(encoding="utf8"))
    if type(data) is not dict or not data.keys() <= KEYS:
        raise ValueError("本机工具配置包含未支持字段")
    for key, value in data.items():
        if not isinstance(value, str) or not value or not Path(value).is_absolute():
            raise ValueError("工具位置须为非空绝对路径")
        # Explicit process configuration has priority, including an empty value.
        os.environ.setdefault(key, value)
