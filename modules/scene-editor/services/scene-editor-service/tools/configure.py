"""Save this machine's validated tool paths for the editor startup."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile

_spec = importlib.util.spec_from_file_location("scene_local_paths", Path(__file__).resolve().parents[1] / "api/app/local_paths.py")
_paths = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_paths)
machine_file = _paths.machine_file


def configure(output: Path, blender: Path | None, roadgen: Path | None, esmini: Path | None):
    result = {}
    if blender:
        blender = blender.resolve(strict=True)
        probe = subprocess.run([str(blender), "--version"], capture_output=True,
                               text=True, check=True, timeout=30)
        if not probe.stdout.startswith("Blender 4.5.18"):
            raise ValueError("需要已验证的 Blender 4.5.18")
        result["SCENE_EDITOR_BLENDER"] = str(blender)
    if roadgen:
        roadgen = roadgen.resolve(strict=True)
        if not (roadgen / "upstream-lock.json").is_file():
            raise ValueError("缺少已安装 roadgen 的版本清单")
        result["SCENE_EDITOR_ROADGEN_HOME"] = str(roadgen)
    if esmini:
        esmini = esmini.resolve(strict=True)
        if not esmini.is_file():
            raise ValueError("esmini 必须为可执行文件")
        result["ESMINI_BIN"] = str(esmini)
    if not result:
        raise ValueError("至少指定一个工具路径")
    output = output.absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=output.parent,
                                     delete=False, prefix=".tools-") as temporary:
        json.dump(result, temporary, ensure_ascii=False, indent=2)
        temporary.write("\n")
        pending = Path(temporary.name)
    try:
        os.replace(pending, output)
    finally:
        pending.unlink(missing_ok=True)
    print("配置已保存至 " + str(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blender", type=Path)
    parser.add_argument("--roadgen-home", type=Path)
    parser.add_argument("--esmini", type=Path)
    parser.add_argument("--output", type=Path, default=machine_file(".local-tools.json"))
    args = parser.parse_args()
    configure(args.output, args.blender, args.roadgen_home, args.esmini)
