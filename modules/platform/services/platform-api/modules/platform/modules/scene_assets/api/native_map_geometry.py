"""Public read-only gateway map geometry; no source-file registration."""
import asyncio
import inspect

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from cluster_runtime.native_map_geometry import validate_map_geometry
from ..contracts import READ_ROLES


def build_native_map_router(read_geometry, principal):
    router = APIRouter(prefix='/api/v1/scene-assets')

    @router.get('/native-map-geometry')
    async def read(request: Request):
        actor = principal(request)
        if inspect.isawaitable(actor): actor = await actor
        if actor is None: raise HTTPException(401, '请先登录')
        if actor.get('role') not in READ_ROLES: raise HTTPException(403, '当前账户没有地图读取权限')
        if request.query_params: raise HTTPException(422, '原生地图不接受客户端来源覆盖')
        try:
            async with asyncio.timeout(30):
                value = validate_map_geometry(await read_geometry())
            return JSONResponse({'code': 0, 'message': 'success', 'data': value},
                                headers={'Cache-Control': 'no-store'})
        except (ValueError, TypeError, KeyError):
            raise HTTPException(502, '原生地图回读身份、摘要或范围无效') from None
        except Exception:
            raise HTTPException(503, '原生地图回读不可用；未改变场景或运行资格') from None

    return router
