"""Bounded deployment-authenticated exam request decoding."""
import asyncio
import hmac

from fastapi import HTTPException
from cluster_runtime.transport import strict_json


def exam_readers(execution_key, enabled):
    def authorize(request):
        if not enabled or not execution_key:
            raise HTTPException(503, "exam execution disabled")
        supplied = request.headers.getlist("x-aistar-execution-key")
        if len(supplied) != 1 or not hmac.compare_digest(supplied[0], execution_key):
            raise HTTPException(401, "deployment execution credential required")

    async def body(request):
        authorize(request)
        raw = bytearray()
        try:
            async with asyncio.timeout(3):
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > 4 * 1024 * 1024:
                        raise HTTPException(413, "exam plan too large")
                    raw.extend(chunk)
        except TimeoutError:raise HTTPException(408,"exam plan read deadline exceeded") from None
        try:value = strict_json(raw)
        except (ValueError,RecursionError):raise HTTPException(422,"strict finite JSON object required") from None
        if not isinstance(value, dict):
            raise HTTPException(422, "exam object required")
        return value

    return authorize, body
