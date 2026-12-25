"""Data catalog and replay APIs owned by data storage."""
from fastapi import APIRouter


def build_router(runtime):
    from ..modules.data_center.api.router import build_router as build_data_center
    from ..modules.replay.api.router import build_router as build_replay
    router = APIRouter()
    router.include_router(build_data_center(runtime))
    router.include_router(build_replay(runtime))
    return router
