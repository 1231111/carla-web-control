"""Reception limits and malformed input without external services or storage."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

from fastapi import FastAPI
import httpx
import pytest
from starlette.requests import Request

from app.authoring_import import MAX_BUNDLE_BYTES
from app.bounded_http import read_json_limited, read_limited
from app.export_contract import ExportError
from app.import_routes import create_import_router


def request_for(chunks, headers=()):
    remaining = iter(chunks)
    calls = []

    async def receive():
        chunk = next(remaining)
        calls.append(chunk)
        return {"type": "http.request", "body": chunk, "more_body": True}

    request = Request({"type": "http", "method": "POST", "path": "/test",
                       "headers": list(headers), "query_string": b""}, receive)
    request.body = AsyncMock(side_effect=AssertionError("must not buffer with request.body"))
    return request, calls


def complete_request(chunks, headers=()):
    chunks = list(chunks)
    request, calls = request_for(chunks, headers)
    index = 0

    async def receive():
        nonlocal index
        chunk = chunks[index]
        index += 1
        calls.append(chunk)
        return {"type": "http.request", "body": chunk, "more_body": index < len(chunks)}

    request._receive = receive
    return request, calls


def test_exact_byte_limit_accepts_chunks_without_body_cache():
    raw = "场景".encode()
    request, calls = complete_request([raw[:2], raw[2:]], [(b"content-length", b"6")])
    assert asyncio.run(read_limited(request, 6)) == raw
    assert len(calls) == 2
    assert not hasattr(request, "_body")
    request.body.assert_not_awaited()


def test_overflow_stops_at_crossing_chunk_without_consuming_tail():
    request, calls = request_for([b"abc", b"def", b"unread", b"also-unread"])
    with pytest.raises(ExportError) as failure:
        asyncio.run(read_limited(request, 4))
    assert (failure.value.code, failure.value.status) == ("request_size_limit", 413)
    assert calls == [b"abc", b"def"]
    assert not hasattr(request, "_body")


def test_oversized_content_length_rejects_before_first_receive():
    request, calls = request_for([b"unread"], [(b"content-length", b"999999999999999999999999999")])
    with pytest.raises(ExportError) as failure:
        asyncio.run(read_limited(request, 4))
    assert failure.value.status == 413
    assert calls == []


@pytest.mark.parametrize("headers", [
    [(b"content-length", b"-1")], [(b"content-length", b"+1")],
    [(b"content-length", b"1, 1")], [(b"content-length", b"one")],
    [(b"content-length", b"")],
    [(b"content-length", b"1"), (b"content-length", b"1")],
])
def test_invalid_or_repeated_length_is_rejected_without_consuming(headers):
    request, calls = request_for([b"unread"], headers)
    with pytest.raises(ExportError) as failure:
        asyncio.run(read_limited(request, 4))
    assert (failure.value.code, failure.value.status) == ("invalid_content_length", 400)
    assert calls == []


def test_content_length_does_not_allow_actual_overflow():
    request, calls = request_for([b"abc", b"def", b"unread"], [(b"content-length", b"1")])
    with pytest.raises(ExportError) as failure:
        asyncio.run(read_limited(request, 4))
    assert failure.value.status == 413
    assert len(calls) == 2


@pytest.mark.parametrize("declared", [b"0", b"1", b"4"])
def test_mismatched_length_rejected_after_bounded_reception(declared):
    request, _ = complete_request([b"abc"], [(b"content-length", declared)])
    with pytest.raises(ExportError) as failure:
        asyncio.run(read_limited(request, 4))
    assert (failure.value.code, failure.value.status) == ("invalid_content_length", 400)


def test_empty_body_and_zero_length_are_valid_for_byte_reader():
    request, _ = complete_request([b""], [(b"content-length", b"000")])
    assert asyncio.run(read_limited(request, 0)) == b""


def test_stalled_receive_times_out_and_cancels_wait():
    async def check():
        cleaned = False

        async def receive():
            nonlocal cleaned
            try:
                await asyncio.Event().wait()
            finally:
                cleaned = True

        request = Request({"type": "http", "headers": []}, receive)
        with pytest.raises(ExportError) as failure:
            await read_limited(request, 4, timeout=0.03)
        assert (failure.value.code, failure.value.status) == ("request_timeout", 408)
        assert cleaned

    asyncio.run(check())


def test_trickling_chunks_share_one_total_deadline():
    async def check():
        calls = 0

        async def receive():
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.02)
            return {"type": "http.request", "body": b"x", "more_body": True}

        request = Request({"type": "http", "headers": []}, receive)
        with pytest.raises(ExportError) as failure:
            await read_limited(request, 100, timeout=0.03)
        assert failure.value.status == 408
        assert calls <= 2

    asyncio.run(check())


def test_disconnect_is_a_controlled_input_error():
    async def receive():
        return {"type": "http.disconnect"}

    request = Request({"type": "http", "headers": []}, receive)
    with pytest.raises(ExportError) as failure:
        asyncio.run(read_limited(request, 4))
    assert (failure.value.code, failure.value.status) == ("client_disconnected", 400)


def test_callers_cancellation_propagates_and_cleans_receive():
    async def check():
        started = asyncio.Event()
        cleaned = False

        async def receive():
            nonlocal cleaned
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaned = True

        request = Request({"type": "http", "headers": []}, receive)
        job = asyncio.create_task(read_limited(request, 4))
        await started.wait()
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
        assert cleaned

    asyncio.run(check())


def test_strict_json_accepts_utf8_and_valid_surrogate_pairs():
    raw = '{"name":"场景", "emoji":"\\ud83d\\ude97", "n":2.5}'.encode()
    request, _ = complete_request([raw])
    assert asyncio.run(read_json_limited(request, len(raw))) == {
        "name": "场景", "emoji": "🚗", "n": 2.5}


@pytest.mark.parametrize("raw", [
    b'{"a":1,"a":2}', b'{"nested":{"a":1,"\\u0061":2}}',
    b'{"n":NaN}', b'{"n":Infinity}', b'{"n":-Infinity}', b'{"n":1e99999}',
    b'{"text":"\\ud800"}', b'{"\\udfff":1}',
    b'{"text":"\xff"}', b'{"text":"\xed\xa0\x80"}',
    b'\xff\xfe{\x00}\x00', b'{', b'{} trailing', b'',
])
def test_strict_json_rejects_duplicates_nonfinite_invalid_unicode_and_syntax(raw):
    request, _ = complete_request([raw])
    with pytest.raises(ExportError) as failure:
        asyncio.run(read_json_limited(request, len(raw)))
    assert failure.value.status == 400
    assert failure.value.code in {"invalid_json", "invalid_encoding"}


def test_import_http_rejects_oversize_before_consuming_tail():
    async def check():
        app = FastAPI()
        app.include_router(create_import_router())
        consumed = []

        async def body():
            consumed.append("limit")
            yield b"x" * MAX_BUNDLE_BYTES
            consumed.append("crossing")
            yield b"x"
            raise AssertionError("oversized import consumed the remaining body")

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post("/api/v1/scene-import/validate", content=body())
        assert response.status_code == 413
        assert response.json()["code"] == "request_size_limit"
        assert consumed == ["limit", "crossing"]

    asyncio.run(check())


def test_import_semantic_failure_remains_422_after_bounded_reception():
    async def check():
        app = FastAPI()
        app.include_router(create_import_router())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post("/api/v1/scene-import/validate", content=b"not a bundle")
        assert response.status_code == 422
        assert response.json()["contract"] == "aw-hil.scene-export/1"

    asyncio.run(check())
