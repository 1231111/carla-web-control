"""Public scene-owned port for official-native immutable scene versions."""
from ..domain.official_scenes import OfficialScenes
import asyncio
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool


async def current_native_source(gateway):
    """Fresh, bounded asynchronous authority read; never a client/catalog cache."""
    from ..contracts.official_scene_contract import validate_native_source
    try:
        async with asyncio.timeout(30):
            source = await gateway.exam_native_source()
            return await run_in_threadpool(validate_native_source,source)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "native_source_unavailable：完整原生目录读取失败或超时；未授予保存/发布/执行资格") from exc


__all__=["OfficialScenes", "current_native_source"]
