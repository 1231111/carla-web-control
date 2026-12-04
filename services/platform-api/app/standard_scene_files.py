"""Original OpenDRIVE/OpenSCENARIO files in the scenario library. No engine access."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
import tempfile
from urllib.parse import quote
from xml.parsers import expat
from zipfile import ZIP_STORED, ZipFile

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

MAX_BYTES = 16 * 1024 * 1024
KINDS = {".xodr": "OpenDRIVE", ".xosc": "OpenSCENARIO"}


def inspect_xml(name: str, raw: bytes) -> dict:
    kind = KINDS.get(Path(name).suffix.lower())
    if not kind or len(name) > 200 or any(c in "/\\" or ord(c) < 32 for c in name):
        raise ValueError("请选择 .xosc 或 .xodr 文件")
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("文件须为 1 字节至 16 MiB")
    # Expat only visits element names/selected attributes. No external file,
    # network, entity declarations, or stylesheet is opened.
    parser = expat.ParserCreate(namespace_separator="}")
    path = []
    header = None
    counts = dict(roads=0, junctions=0, entities=0, stories=0)
    map_ref = None
    has_storyboard = False
    tags = 0

    def start(tag, attrs):
        nonlocal header, map_ref, has_storyboard, tags
        tags += 1
        if tags > 500_000 or len(path) >= 128:
            raise ValueError("XML 节点数量或嵌套深度超限")
        tag = tag.rsplit("}", 1)[-1]
        path.append(tag)
        if len(path) == 1 and tag != kind:
            raise ValueError(f"文件扩展名要求 XML 根节点为 {kind}")
        if len(path) == 2:
            if tag == ("header" if kind == "OpenDRIVE" else "FileHeader"):
                if header is not None:
                    raise ValueError("文件头重复")
                major, minor = attrs.get("revMajor", ""), attrs.get("revMinor", "")
                if not re.fullmatch(r"[0-9]{1,3}", major) or not re.fullmatch(r"[0-9]{1,3}", minor):
                    raise ValueError("文件头缺少有效的 revMajor / revMinor")
                header = f"{int(major)}.{int(minor)}"
            elif kind == "OpenDRIVE" and tag == "road":
                counts["roads"] += 1
            elif kind == "OpenDRIVE" and tag == "junction":
                counts["junctions"] += 1
            elif kind == "OpenSCENARIO" and tag == "Storyboard":
                has_storyboard = True
        elif len(path) == 3 and kind == "OpenSCENARIO":
            if path[1:] == ["Entities", "ScenarioObject"]:
                counts["entities"] += 1
            elif path[1:] == ["Storyboard", "Story"]:
                counts["stories"] += 1
            elif path[1:] == ["RoadNetwork", "LogicFile"]:
                map_ref = attrs.get("filepath", "")[:512]

    def reject_dtd(*_args):
        raise ValueError("场景文件不接受 DTD 或实体声明")

    parser.StartDoctypeDeclHandler = reject_dtd
    parser.EntityDeclHandler = reject_dtd
    parser.StartElementHandler = start
    parser.EndElementHandler = lambda tag: path.pop()
    try:
        parser.Parse(raw, True)
    except (expat.ExpatError, LookupError) as exc:
        raise ValueError(f"XML 解析失败：{exc}") from exc
    if not header:
        raise ValueError("缺少标准文件头")
    if kind == "OpenDRIVE" and not counts["roads"]:
        raise ValueError("路网文件至少需要一条 road")
    if kind == "OpenSCENARIO" and not has_storyboard:
        raise ValueError("场景文件缺少 Storyboard")
    return {"id": hashlib.sha256(raw).hexdigest(), "fileName": name, "format": kind,
            "revision": header, "bytes": len(raw), "mapReference": map_ref, **counts}


class StandardSceneFiles:
    """One atomic container per content hash, with a small separately readable manifest."""
    def __init__(self, directory: Path):
        self.directory = directory

    def save(self, name: str, raw: bytes) -> dict:
        summary = inspect_xml(name, raw)
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / (summary["id"] + ".zip")
        if path.is_file():
            with ZipFile(path) as archive:
                return json.loads(archive.read("summary.json"))
        with tempfile.NamedTemporaryFile(dir=self.directory, suffix=".tmp", delete=False) as temp:
            tmp = Path(temp.name)
        try:
            with ZipFile(tmp, "w", compression=ZIP_STORED) as archive:
                archive.writestr("summary.json", json.dumps(summary, ensure_ascii=False))
                archive.writestr("original", raw)
            # Two workers importing identical bytes share the first complete
            # manifest, including the original name returned in both receipts.
            try:
                os.link(tmp, path)
            except FileExistsError:
                with ZipFile(path) as archive:
                    return json.loads(archive.read("summary.json"))
        finally:
            tmp.unlink(missing_ok=True)
        return summary

    def list(self):
        rows = []
        for path in sorted(self.directory.glob("*.zip"), key=lambda p: p.stat().st_mtime_ns, reverse=True):
            with ZipFile(path) as archive:
                rows.append(json.loads(archive.read("summary.json")))
        return rows

    def original(self, source_id: str):
        if not re.fullmatch(r"[0-9a-f]{64}", source_id):
            raise FileNotFoundError
        with ZipFile(self.directory / (source_id + ".zip")) as archive:
            summary = json.loads(archive.read("summary.json"))
            return summary["fileName"], archive.read("original")


def create_standard_scene_router(directory, ok, require_perm, audit):
    files = StandardSceneFiles(directory)
    router = APIRouter(prefix="/api/v1/scenarios/source-files")

    @router.get("")
    def list_sources():
        return ok({"files": files.list()})

    @router.post("")
    async def import_source(request: Request, name: str = Query(min_length=1, max_length=200)):
        actor = require_perm(request, "write")
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > MAX_BYTES:
                raise HTTPException(413, "场景文件超过 16 MiB")
            raw.extend(part)
        try:
            summary = await run_in_threadpool(files.save, name, bytes(raw))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        audit(actor, "import-source", "scenario", summary["id"], name)
        return ok(summary)

    @router.get("/{source_id}/original")
    def download(source_id: str):
        try:
            name, raw = files.original(source_id)
        except FileNotFoundError as exc:
            raise HTTPException(404, "找不到场景源文件") from exc
        return Response(raw, media_type="application/octet-stream", headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}",
            "X-Content-Type-Options": "nosniff",
        })

    return router
