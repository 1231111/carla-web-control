"""Install the pinned offline road generator into a new external directory.

For an air-gapped host supply --cache with wheel/ and xsd/ subdirectories
and prepopulate npm's own cache, then pass --offline. No global installation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen

TOOLS = Path(__file__).resolve().parent
LOCK = json.loads((TOOLS / "upstream-lock.json").read_bytes())


def verify(path, expected):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"摘要不符，拒绝安装 {path.name}")


def acquire(item, relative, stage, cache):
    target = stage / relative / item["file"]
    target.parent.mkdir(exist_ok=True)
    if cache:
        cache_file = cache / relative / item["file"]
        if cache_file.is_symlink() or not cache_file.is_file():
            raise ValueError(f"缓存文件不存在或是符号链接 {cache_file.name}")
        source = cache_file.open("rb")
    else:
        source = urlopen(item["url"], timeout=90)
    with source:
        data = source.read(item["size"] + 1)
    if len(data) != item["size"]:
        raise ValueError(f"下载文件长度不符 {target.name}")
    target.write_bytes(data)
    verify(target, item["sha256"])


def install(home: Path, cache: Path | None, offline: bool):
    if not home.is_absolute() or home.is_symlink():
        raise ValueError("工具安装位置须为绝对路径，不能使用符号链接")
    home = home.resolve()
    if home.exists() or home.is_relative_to(TOOLS.parents[1]):
        raise ValueError("请指定模块目录之外尚不存在的版本目录")
    if offline and cache is None:
        raise ValueError("离线安装需要 --cache 指向已核验的 wheel 与 xsd 目录")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm or not shutil.which("node"):
        raise ValueError("未找到 Node.js 和 npm，请使用 Node.js 24")
    home.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home.parent) as work:
        stage = Path(work) / "install"
        stage.mkdir()
        for name in ("package.json", "package-lock.json", "upstream-lock.json"):
            shutil.copyfile(TOOLS / name, stage / name)
        acquire(LOCK["wheel"], "wheel", stage, cache)
        for item in LOCK["xsd"]:
            acquire(item, "xsd", stage, cache)
        command = [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"]
        if offline:
            command.append("--offline")
        subprocess.run(command, cwd=stage, timeout=300, check=True)
        for name, digest in LOCK["runtimeFiles"].items():
            verify(stage / name, digest)
        stage.rename(home)
    print(f"SCENE_EDITOR_ROADGEN_HOME={home}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    try:
        install(args.home, args.cache, args.offline)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"roadgen 安装失败: {exc}")
