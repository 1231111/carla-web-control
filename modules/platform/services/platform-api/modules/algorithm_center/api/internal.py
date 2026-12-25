"""Internal service-to-service algorithm snapshot and directory read ports."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..application.catalog import AlgorithmCatalog, AlgorithmCatalogError


def build_internal_router(catalog: AlgorithmCatalog) -> APIRouter:
    router = APIRouter(prefix="/internal/v1/algorithm-center")

    @router.get("/versions/{reference}")
    async def resolve_version(reference: str):
        try:
            return catalog.resolve_version(reference)
        except AlgorithmCatalogError as exc:
            raise HTTPException(exc.status, exc.message) from exc

    @router.get("/records")
    async def list_records():
        return {"schemaVersion": "aw-hil.algorithm-record-list/1", "algorithms": catalog.list(include_current_file=False)}

    return router
