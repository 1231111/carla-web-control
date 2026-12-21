"""ActorAsset/1 registry helpers. The caller injects the platform resources table and writer."""
from __future__ import annotations

import copy
import hashlib
import re
import uuid
from datetime import datetime, timezone
from typing import Callable

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .actor_asset_files import ActorAssetFileStore, MAX_ASSET_BYTES
from .authoring_schema_v1 import ActorAsset, ASSET_CONTRACT

ASSET_RESOURCE_TYPE = "actor-asset"
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


class ActorAssetWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset: dict
    expectedVersion: int | None = Field(default=None, ge=1)


def _now(): return datetime.now(timezone.utc).isoformat()


def validate_asset(value: dict) -> dict:
    try:
        return ActorAsset.model_validate(value).model_dump(mode="json")
    except ValidationError as exc:
        raise ValueError("资产契约校验失败：" + "; ".join(".".join(map(str, e["loc"])) + " " + e["msg"] for e in exc.errors()[:20])) from exc


class ActorAssetRegistry:
    def __init__(self, resources: dict, persist: Callable[[dict, dict | None], None],
                 references: Callable[[str], list[dict]], files: ActorAssetFileStore):
        self.resources, self.persist, self.references, self.files = resources, persist, references, files

    def _rows(self): return [r for r in self.resources.values() if r.get("type") == ASSET_RESOURCE_TYPE]

    def list(self): return copy.deepcopy(self._rows())

    def public(self, row: dict) -> dict:
        config = copy.deepcopy(row.get("config") or {})
        digest = ((config.get("source") or {}).get("sha256"))
        availability_error = None
        try:
            if digest: self.files.read(digest); available = True
            else: available = False; availability_error = "asset_file_missing"
        except FileNotFoundError:
            available = False; availability_error = "asset_file_missing"
        except RuntimeError:
            available = False; availability_error = "asset_hash_mismatch"
        except ValueError:
            available = False; availability_error = "asset_file_invalid"
        config.update({"resourceId": row.get("id"), "available": available,
                       "availabilityError": availability_error,
                       "previewUrl": f"/api/v1/resources/actor-assets/{row['assetId']}/files/{digest}" if digest else None,
                       "originalUrl": f"/api/v1/resources/actor-assets/{row['assetId']}/files/{digest}" if digest else None})
        return config

    def get(self, asset_id: str, version: int | None = None):
        rows = [r for r in self._rows() if r["assetId"] == asset_id]
        if not rows: raise KeyError(asset_id)
        latest = max(rows, key=lambda r: r["version"])
        if version is None or version == latest["version"]: return copy.deepcopy(latest)
        for row in rows:
            if row["version"] == version: return copy.deepcopy(row)
        for item in latest.get("history", []):
            if item.get("version") == version: return copy.deepcopy(item)
        raise KeyError(f"{asset_id}@{version}")

    def create(self, value: dict, raw: bytes | None = None):
        asset = validate_asset(value)
        if any(r["assetId"] == asset["assetId"] and r["version"] == asset["version"] for r in self._rows()):
            raise ValueError("资产编号与版本已存在")
        if raw is not None:
            digest = self.files.write(raw, asset["source"]["sha256"])
            if digest != asset["source"]["sha256"]: raise ValueError("资产原件摘要不一致")
        else:
            try: self.files.read(asset["source"]["sha256"])
            except (FileNotFoundError, RuntimeError, ValueError) as exc:
                raise ValueError("资产原件缺失，禁止登记") from exc
        rec = {"id": "actor-asset:" + uuid.uuid4().hex, "type": ASSET_RESOURCE_TYPE,
               "assetId": asset["assetId"], "version": asset["version"], "name": asset["name"],
               "config": asset, "history": [], "status": "active", "createdAt": _now(), "updatedAt": _now()}
        self.resources[rec["id"]] = rec
        try:
            self.persist(rec, None)
        except BaseException:
            self.resources.pop(rec["id"], None)
            raise
        return copy.deepcopy(rec)

    def update(self, asset_id: str, value: dict, expected: int | None):
        current = self.get(asset_id)
        if expected is None: raise RuntimeError("428:更新资产必须携带 expectedVersion")
        if expected != current["version"]: raise RuntimeError("412:资产版本已变化，请重新加载")
        asset = validate_asset(value)
        if asset["assetId"] != asset_id or asset["version"] != current["version"] + 1:
            raise ValueError("更新必须保持资产编号并将版本递增一版")
        rec = next(r for r in self._rows() if r["assetId"] == asset_id and r["version"] == current["version"])
        previous = copy.deepcopy(rec)
        rec["history"] = [{"version": rec["version"], "config": rec["config"], "updatedAt": rec["updatedAt"]}] + rec.get("history", [])
        rec.update(version=asset["version"], config=asset, name=asset["name"], updatedAt=_now())
        self.persist(rec, previous); return copy.deepcopy(rec)

    def delete(self, asset_id: str, expected: int | None):
        current = self.get(asset_id)
        if expected is None: raise RuntimeError("428:删除资产必须携带 expectedVersion")
        if expected != current["version"]: raise RuntimeError("412:资产版本已变化，请重新加载")
        refs = self.references(asset_id)
        if refs: raise PermissionError("资产仍被场景或任务引用，禁止删除")
        current["status"] = "retired"; current["retiredAt"] = _now()
        rec = next(r for r in self._rows() if r["assetId"] == asset_id and r["version"] == current["version"])
        previous = copy.deepcopy(rec); rec.update(current); self.persist(rec, previous)
        return {"retired": asset_id, "version": current["version"]}


def create_actor_asset_router(registry: ActorAssetRegistry, actor: Callable[[Request, str], dict] | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/v1/resources/actor-assets")
    def auth(request, action):
        if not request.headers.get("x-aw-user"): raise HTTPException(401, "资产接口需要有效的主平台身份")
        return actor(request, action) if actor else {}
    @router.get("")
    async def list_assets(request: Request):
        auth(request, "read"); rows = registry.list()
        return {"code": 0, "message": "成功", "data": {"assets": [registry.public(row) for row in rows], "total": len(rows)}}
    @router.get("/{asset_id}")
    async def get_asset(request: Request, asset_id: str, version: int | None = None):
        auth(request, "read")
        try: row = registry.get(asset_id, version)
        except KeyError: raise HTTPException(404, "未找到资产版本")
        return {"code": 0, "message": "成功", "data": registry.public(row)}
    @router.post("")
    async def create(request: Request, body: ActorAssetWrite):
        auth(request, "write")
        try: row = registry.create(body.asset)
        except (ValueError, ValidationError) as exc: raise HTTPException(422, str(exc))
        return {"code": 0, "message": "成功", "data": row}
    @router.post("/files")
    async def upload_unbound_file(request: Request):
        auth(request, "write")
        expected = request.headers.get("x-asset-sha256")
        raw = await request.body()
        try:
            digest = registry.files.write(raw, expected)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"code": 0, "message": "成功", "data": {"sha256": digest, "bytes": len(raw), "storageVerified": True}}
    @router.put("/{asset_id}")
    async def update(request: Request, asset_id: str, body: ActorAssetWrite):
        auth(request, "write")
        try: row = registry.update(asset_id, body.asset, body.expectedVersion)
        except RuntimeError as exc:
            code, _, msg = str(exc).partition(":"); raise HTTPException(int(code), msg)
        except (ValueError, KeyError) as exc: raise HTTPException(422, str(exc))
        return {"code": 0, "message": "成功", "data": row}
    @router.delete("/{asset_id}")
    async def delete(request: Request, asset_id: str, expectedVersion: int | None = None):
        auth(request, "delete")
        try: result = registry.delete(asset_id, expectedVersion)
        except RuntimeError as exc:
            code, _, msg = str(exc).partition(":"); raise HTTPException(int(code), msg)
        except (KeyError, PermissionError) as exc: raise HTTPException(409, str(exc))
        return {"code": 0, "message": "成功", "data": result}
    @router.post("/{asset_id}/files")
    async def upload_file(request: Request, asset_id: str):
        auth(request, "write")
        try: current = registry.get(asset_id)
        except KeyError: raise HTTPException(404, "未找到资产")
        raw = await request.body()
        try:
            digest = registry.files.write(raw, current["config"]["source"]["sha256"])
        except ValueError as exc: raise HTTPException(422, str(exc))
        return {"code": 0, "message": "成功", "data": {"assetId": asset_id, "sha256": digest, "bytes": len(raw), "storageVerified": True}}
    @router.get("/{asset_id}/files/{digest}")
    async def download_file(request: Request, asset_id: str, digest: str):
        auth(request, "read")
        try: registry.get(asset_id)
        except KeyError: raise HTTPException(404, "未找到资产")
        try: raw = registry.files.read(digest)
        except FileNotFoundError: raise HTTPException(410, "资产原件缺失")
        except RuntimeError: raise HTTPException(409, "资产原件摘要不一致")
        return Response(content=raw, media_type="model/gltf-binary", headers={"ETag": f'"{digest}"', "Content-Disposition": f'attachment; filename="{digest}.glb"'})
    @router.get("/{asset_id}/versions/{version}/files/{digest}")
    async def download_version_file(request: Request, asset_id: str, version: int, digest: str):
        auth(request, "read")
        try: row = registry.get(asset_id, version)
        except KeyError: raise HTTPException(404, "未找到资产版本")
        expected = ((row.get("config") or {}).get("source") or {}).get("sha256")
        if digest != expected: raise HTTPException(409, "资产摘要与版本不一致")
        try: raw = registry.files.read(digest)
        except FileNotFoundError: raise HTTPException(410, "资产原件缺失")
        except RuntimeError: raise HTTPException(409, "资产原件摘要不一致")
        return Response(content=raw, media_type="model/gltf-binary", headers={"ETag": f'"{digest}"', "Content-Disposition": f'attachment; filename="{digest}.glb"'})
    return router
