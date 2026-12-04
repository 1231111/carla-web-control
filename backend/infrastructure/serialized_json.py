"""Encode known JSON payloads in synchronous endpoint worker threads.

Returning a ready Response avoids FastAPI's recursive jsonable_encoder on
the ASGI event loop for large point clouds and map geometry. Wire JSON stays
the same; no points, precision, fields or source frequency are removed.
"""
import json

from fastapi.responses import Response


def json_response(payload):
    return Response(json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
                    media_type="application/json")
