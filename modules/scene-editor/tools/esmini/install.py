"""Install the fixed official Windows offline validator outside the module.

The repository distributes only a manifest and upstream license. Downloads
must match the fixed archive bytes/SHA. No PATH edits or service restarts.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import shutil
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

TOOLS = Path(__file__).resolve().parent


def install(home: Path, archive: Path | None = None):
    lock = json.loads((TOOLS / "upstream-lock.json").read_bytes())
    if not home.is_absolute() or home.exists() or home.is_symlink():
        raise ValueError("请指定源码外尚不存在的绝对版本目录")
    if home.resolve().is_relative_to(TOOLS.parents[1]):
        raise ValueError("工具必须安装在场景模块之外")
    home.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home.parent, prefix="esmini-install-") as work:
        work = Path(work)
        staged = work / "release.zip"
        expected = lock["release"]
        digest, total = sha256(), 0
        if archive is not None:
            if not archive.is_file() or archive.is_symlink():
                raise ValueError("离线压缩包不存在或是链接")
            stream = archive.open("rb")
        else:
            stream = urlopen(expected["url"], timeout=60)
        with stream, staged.open("wb") as target:
            while chunk := stream.read(256 * 1024):
                total += len(chunk)
                if total > expected["bytes"]:
                    raise ValueError("下载超过固定发行包长度")
                digest.update(chunk)
                target.write(chunk)
        if total != expected["bytes"] or digest.hexdigest() != expected["sha256"]:
            raise ValueError("esmini发行包长度或官方摘要不符")
        root = work / "installation"
        root.mkdir()
        with ZipFile(staged) as package:
            names = package.namelist()
            if len(names) != len(set(names)):
                raise ValueError("发行包含重复路径")
            for item in lock["requiredFiles"]:
                relative = PurePosixPath(item["path"])
                if str(relative) != item["path"] or relative.is_absolute() or ".." in relative.parts or "\\" in item["path"]:
                    raise ValueError("工具锁含非法路径")
                name = expected["archiveRoot"] + "/" + item["path"]
                entry = package.getinfo(name)
                if entry.file_size != item["bytes"] or entry.flag_bits & 1:
                    raise ValueError("发行文件长度或加密方式不符")
                data = package.read(name)
                if sha256(data).hexdigest() != item["sha256"]:
                    raise ValueError("工具文件摘要不符：" + item["path"])
                target = root.joinpath(*relative.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        shutil.copyfile(TOOLS / "LICENSE.md", root / "LICENSE.md")
        shutil.copyfile(TOOLS / "upstream-lock.json", root / "upstream-lock.json")
        root.rename(home)
    print("ESMINI_BIN=" + str(home / lock["executable"]))
    print("安装完成不代表工具ready，服务仍须实际版本探针和逐场景产物复验。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--archive", type=Path, help="固定版本离线ZIP")
    args = parser.parse_args()
    install(args.home, args.archive)
