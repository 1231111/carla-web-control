"""Bounded request reception shared by scene import and export endpoints."""
from __future__ import annotations

import asyncio
import json
import math
import re
from typing import Any

from starlette.requests import ClientDisconnect, Request

from .export_contract import ExportError


def _declared_length(request: Request, limit: int) -> int | None:
    values = request.headers.getlist("content-length")
    if not values:
        return None
    if len(values) != 1 or not re.fullmatch(r"[0-9]+", values[0].strip()):
        raise ExportError("invalid_content_length", "请求长度声明无效或重复", status=400)
    # Compare as decimal text before int(), including arbitrarily long headers.
    value = values[0].strip().lstrip("0") or "0"
    maximum = str(limit)
    if len(value) > len(maximum) or (len(value) == len(maximum) and value > maximum):
        raise ExportError("request_size_limit", f"请求超过 {limit} 字节上限", status=413)
    return int(value)


async def read_limited(request: Request, limit: int, timeout: float = 15) -> bytes:
    """Read at most limit bytes under one total deadline, without body caching.

    Content-Length can reject before reception, but every chunk is still
    counted. A rejected stream is closed without consuming remaining chunks.
    Cancellation by the caller propagates unchanged.
    """
    if type(limit) is not int or limit < 0:
        raise ValueError("limit must be a non-negative integer")
    if not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive and finite")
    try:
        async with asyncio.timeout(timeout):
            declared = _declared_length(request, limit)
            buffer = bytearray()
            stream = request.stream()
            try:
                async for chunk in stream:
                    if len(chunk) > limit - len(buffer):
                        raise ExportError("request_size_limit", f"请求超过 {limit} 字节上限", status=413)
                    buffer.extend(chunk)
            finally:
                await stream.aclose()
            if declared is not None and declared != len(buffer):
                raise ExportError("invalid_content_length", "请求正文与长度声明不一致", status=400)
            return bytes(buffer)
    except TimeoutError as exc:
        raise ExportError("request_timeout", "接收请求超过总时限", status=408) from exc
    except ClientDisconnect as exc:
        raise ExportError("client_disconnected", "客户端已断开，请求未接收完整", status=400) from exc


def _unique(items):
    value = {}
    for key, item in items:
        if key in value:
            raise ValueError("同一对象包含重复字段")
        value[key] = item
    return value


def _constant(_value):
    raise ValueError("JSON 数值必须有限")


def _float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("JSON 数值必须有限")
    return number


def _unicode(value):
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            item.encode("utf-8", "strict")
        elif isinstance(item, dict):
            for key, child in item.items():
                key.encode("utf-8", "strict")
                pending.append(child)
        elif isinstance(item, list):
            pending.extend(item)


async def read_json_limited(request: Request, limit: int, timeout: float = 15) -> Any:
    """Receive strict UTF-8 JSON; duplicates and non-finite numbers are errors."""
    started = asyncio.get_running_loop().time()
    raw = await read_limited(request, limit, timeout)
    try:
        text = raw.decode("utf-8", "strict")
        value = json.loads(text, object_pairs_hook=_unique, parse_constant=_constant, parse_float=_float)
        _unicode(value)  # JSON escapes must not introduce isolated surrogates.
    except UnicodeError as exc:
        raise ExportError("invalid_encoding", "请求必须是有效 UTF-8，禁止孤立代理字符", status=400) from exc
    except (ValueError, RecursionError, OverflowError) as exc:
        raise ExportError("invalid_json", "请求 JSON 无效，禁止重复字段或非有限数值", status=400) from exc
    if asyncio.get_running_loop().time() - started >= timeout:
        raise ExportError("request_timeout", "解析请求超过总时限", status=408)
    return value
