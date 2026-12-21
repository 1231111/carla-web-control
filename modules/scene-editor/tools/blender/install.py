"""Install one official portable Blender release outside the source checkout."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

TOOLS = Path(__file__).resolve().parent
LOCK = json.loads((TOOLS / "upstream-lock.json").read_bytes())


def install(home: Path, archive: Path | None = None):
    if not home.is_absolute() or home.is_symlink():
        raise ValueError("Blender 安装目录须为绝对路径，不能使用链接")
    home = home.resolve()
    if home.exists() or home.is_relative_to(TOOLS.parents[1]):
        raise ValueError("请指定场景模块之外尚不存在的版本目录")
    home.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home.parent, prefix="blender-install-") as work:
        work = Path(work)
        package = work / LOCK["file"]
        if archive:
            shutil.copyfile(archive.resolve(strict=True), package)
        else:
            with urlopen(LOCK["url"], timeout=90) as source, package.open("xb") as target:
                total = 0
                while chunk := source.read(1024 * 1024):
                    total += len(chunk)
                    if total > LOCK["bytes"]:
                        raise ValueError("Blender 下载超出锁定大小")
                    target.write(chunk)
                    if total % (64 * 1024 * 1024) < len(chunk):
                        print(f"Blender download {total // (1024 * 1024)} MiB", flush=True)
        with package.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if package.stat().st_size != LOCK["bytes"] or digest != LOCK["sha256"]:
            raise ValueError("Blender 原件摘要或大小与官方锁不一致")
        unpacked = work / "unpacked"
        unpacked.mkdir()
        prefix = LOCK["file"].removesuffix(".zip")
        with ZipFile(package) as zipped:
            if zipped.testzip() is not None:
                raise ValueError("Blender 压缩包损坏")
            for item in zipped.infolist():
                path = PurePosixPath(item.filename)
                if (not path.parts or path.parts[0] != prefix or path.is_absolute()
                        or any(p in (".", "..") or ":" in p or "\\" in p for p in path.parts)
                        or item.external_attr >> 16 & 0o170000 not in (0, 0o100000, 0o040000)):
                    raise ValueError("Blender 压缩包包含非法路径或链接")
            zipped.extractall(unpacked)
        candidate = unpacked / prefix
        executable = candidate / "blender.exe"
        result = subprocess.run([str(executable), "--version"], capture_output=True,
                                text=True, check=True, timeout=30)
        if not result.stdout.startswith("Blender " + LOCK["version"]):
            raise ValueError("Blender 版本读回不一致")
        (candidate / "aw-hil-install.json").write_text(
            json.dumps(LOCK, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
        candidate.rename(home)
    print("SCENE_EDITOR_BLENDER=" + str(home / "blender.exe"), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", required=True, type=Path)
    parser.add_argument("--archive", type=Path, help="Previously downloaded official ZIP")
    args = parser.parse_args()
    install(args.home, args.archive)
