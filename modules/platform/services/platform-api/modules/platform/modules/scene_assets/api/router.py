"""Authenticated GET-only catalogue. No execution or write capability is exposed."""
import inspect

from fastapi import APIRouter, HTTPException, Query, Request

from ..contracts import READ_ROLES


def build_catalog_router(catalog, principal):
    router = APIRouter(prefix="/api/v1/scene-assets", tags=["场景与资产只读目录"])

    async def authorize(request):
        actor = principal(request)
        if inspect.isawaitable(actor):
            actor = await actor
        if actor is None:
            raise HTTPException(401, "请先登录")
        if actor.get("role") not in READ_ROLES:
            raise HTTPException(403, "当前账户没有场景资产目录读取权限")
        return actor

    async def perform(callback):
        try:
            return {"code": 0, "message": "success", "data": await callback()}
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except FileNotFoundError:
            raise HTTPException(404, "精确场景资产引用不存在") from None
        except (ValueError, KeyError, TypeError):
            raise HTTPException(422, "场景资产目录、来源或精确版本无效；未授予运行资格") from None
        except OSError:
            raise HTTPException(503, "场景资产目录读取不可用") from None
        except Exception as exc:
            # Existing asset ports preserve their established HTTP status.
            status = getattr(exc, "status", None)
            if isinstance(status, int) and 400 <= status <= 599:
                raise HTTPException(status, "资产精确引用读取失败") from None
            raise

    def single_values(request, allowed):
        if set(request.query_params) - allowed or any(
                len(request.query_params.getlist(key)) != 1 for key in request.query_params):
            raise HTTPException(422, "目录参数必须唯一且属于已发布合同")

    @router.get("/catalog")
    async def listing(request: Request, source: str | None = Query(None, max_length=32),
                      kind: str | None = Query(None, max_length=80),
                      id: str | None = Query(None, min_length=1, max_length=256),
                      offset: int = Query(0, ge=0, le=1000000), limit: int = Query(100, ge=1, le=200)):
        actor = await authorize(request)
        single_values(request, {"source", "kind", "id", "offset", "limit"})
        return await perform(lambda: catalog.list(actor, source=source, kind=kind,
                                                  identity=id, offset=offset, limit=limit))

    @router.get("/resolve")
    async def resolve(request: Request, source: str = Query(..., min_length=1, max_length=32),
                      id: str = Query(..., min_length=1, max_length=256),
                      version: str = Query(..., min_length=1, max_length=256)):
        actor = await authorize(request)
        single_values(request, {"source", "id", "version"})
        return await perform(lambda: catalog.resolve(actor, source, id, version))

    return router
