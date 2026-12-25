"""Bounded HTTP input for the I1 brake-only inference service."""
from __future__ import annotations

import asyncio

from fastapi import HTTPException, Request

from cluster_runtime.braking_contract import CLUSTER_BRAKING_PATH, MAX_REQUEST_BYTES, BrakingContractError
from cluster_runtime.transport import strict_json


def add_braking_route(app, decide):

    @app.post(CLUSTER_BRAKING_PATH)
    async def braking(request: Request):
        if (request.headers.getlist("content-type") != ["application/json"]
                or "content-encoding" in request.headers):
            raise HTTPException(415, "Expected uncompressed JSON")
        lengths = request.headers.getlist("content-length")
        if len(lengths) != 1 or len(lengths[0]) > 10 or not lengths[0].isascii() or not lengths[0].isdecimal():
            raise HTTPException(400, "A single request length is required")
        length = int(lengths[0])
        if not 0 < length <= MAX_REQUEST_BYTES:
            raise HTTPException(413, "Invalid braking request size")
        body = bytearray()
        try:
            async with asyncio.timeout(.05):
                async for part in request.stream():
                    if len(body) + len(part) > length:
                        raise HTTPException(413, "Invalid braking request size")
                    body.extend(part)
                if len(body) != length:
                    raise HTTPException(400, "Truncated braking request")
                return decide(strict_json(body))
        except TimeoutError as exc:
            raise HTTPException(408, "Braking request timed out") from exc
        except BrakingContractError as exc:
            raise HTTPException(422, exc.code) from exc
