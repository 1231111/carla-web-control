"""Read-only SDK road preview, preserving the platform's exact source binding."""
import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
import httpx

from .native_map_contract import MAX_RECEIPT_BYTES, validate_map_geometry
from .document_routes import Failure, _strict_json
from .road_routes import _identity, _bounded


def create_native_map_router(platform_url, timeout, transport):
    router = APIRouter(prefix='/api/v1/scene-editor/roads')

    @router.get('/native-map-geometry')
    async def preview(request: Request):
        try:
            headers = _identity(request)
            if request.query_params: raise Failure(422, '原生地图不接受客户端来源覆盖')
            async with asyncio.timeout(timeout):
                async with httpx.AsyncClient(transport=transport(), timeout=timeout, follow_redirects=False) as client:
                    async with client.stream('GET', platform_url + '/api/v1/scene-assets/native-map-geometry',
                                             headers=headers) as response:
                        if response.status_code != 200:
                            raise Failure(response.status_code if response.status_code in (401, 403, 503) else 502,
                                          '原生地图回读不可用；未改变制作文档或世界')
                        if response.headers.get('content-type', '').split(';')[0] != 'application/json':
                            raise Failure(502, '原生地图响应类型不符')
                        envelope = _strict_json(await _bounded(response, MAX_RECEIPT_BYTES))
            if type(envelope) is not dict or type(envelope.get('code')) is not int or envelope['code'] != 0:
                raise Failure(502, '原生地图响应信封无效')
            value = validate_map_geometry(envelope.get('data'))
            return JSONResponse({'code': 0, 'message': 'success', 'data': value},
                                headers={'Cache-Control': 'no-store'})
        except Failure as error:
            status, message = error.status, str(error)
        except (ValueError, TypeError, KeyError):
            status, message = 502, '原生地图预览身份、摘要或几何样本无效'
        except (httpx.HTTPError, TimeoutError):
            status, message = 503, '原生地图读取超时或不可达'
        return JSONResponse({'code': status, 'message': message, 'data': None}, status_code=status,
                            headers={'Cache-Control': 'no-store'})

    return router
