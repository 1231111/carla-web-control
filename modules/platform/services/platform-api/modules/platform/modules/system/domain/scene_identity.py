"""Scene-editor identity proof; reuse the existing principal policy only."""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from modules.platform.modules.system.domain.run_access import authenticate

CONTRACT = "aw-hil.scene-editor-session/1"


def create_scene_identity_router(users):
    router = APIRouter(prefix="/api/v1/scene-editor/identity")

    @router.post("/verify")
    async def verify(request: Request):
        actor = authenticate(request.headers, users())
        return JSONResponse({"code": 0, "contract": CONTRACT, "data": {
            "userId": actor["id"], "name": actor["name"], "role": actor["role"]}},
            headers={"Cache-Control": "no-store"})

    return router
