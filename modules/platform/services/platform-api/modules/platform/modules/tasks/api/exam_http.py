"""Bounded public exam/HIL configuration parsing after session authorization."""
from __future__ import annotations

import asyncio

from fastapi import HTTPException
from cluster_runtime.transport import strict_json


async def configuration_body(request, *, limit=256 * 1024, timeout=3.):
    media = request.headers.getlist("content-type")
    if len(media) != 1 or media[0].split(";", 1)[0].strip().lower() != "application/json" or "content-encoding" in request.headers:
        raise HTTPException(415, "配置须为未压缩 application/json")
    lengths = request.headers.getlist("content-length")
    expected = None
    if lengths:
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal():
            raise HTTPException(400, "配置长度头无效")
        expected = int(lengths[0])
        if expected > limit: raise HTTPException(413, "配置超过大小限制")
    raw = bytearray()
    try:
        async with asyncio.timeout(timeout):
            async for chunk in request.stream():
                if len(raw) + len(chunk) > limit or expected is not None and len(raw) + len(chunk) > expected:
                    raise HTTPException(413, "配置超过大小限制或声明长度")
                raw.extend(chunk)
    except TimeoutError:
        raise HTTPException(408, "配置读取超时") from None
    if expected is not None and len(raw) != expected: raise HTTPException(400, "配置长度不完整")
    try: value = strict_json(bytes(raw))
    except (ValueError, RecursionError): raise HTTPException(422, "配置须为无重复字段的有限 JSON") from None
    if type(value) is not dict: raise HTTPException(422, "配置必须是对象")
    return value
