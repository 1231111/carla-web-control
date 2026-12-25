"""Repeatable large-JSON A/B on an isolated FastAPI fixture service.

Uses existing FastAPI/Uvicorn plus stdlib only; never imports bootstrap or
contacts the real backend/CARLA. Run from any directory with the backend venv:
    .venv312/Scripts/python.exe modules/simulation/services/simulation-service/tools/verify_json_isolation.py
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import socket
import statistics
import sys
import threading
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "modules/simulation/services/simulation-service"))

import uvicorn
from fastapi import FastAPI
from fastapi.responses import Response
from infrastructure.serialized_json import json_response

OUTPUT = ROOT / "docs" / "verification" / "carla-stability-2026-12-03"


def statistics_ms(values):
    ordered = sorted(values)
    if not ordered:
        raise AssertionError("No latency samples were recorded")
    return {"count": len(values), "p50": round(statistics.median(ordered), 2),
            "p95": round(ordered[max(0, math.ceil(len(ordered) * .95) - 1)], 2),
            "max": round(ordered[-1], 2), "samples": [round(value, 2) for value in values]}


def request(opener, url):
    start = time.perf_counter()
    with opener.open(url, timeout=15) as response:
        assert response.status == 200
        assert response.headers.get_content_type() == "application/json"
        body = response.read()
    return body, (time.perf_counter() - start) * 1000


def measure(origin, endpoint, *, rounds, payload, expected_body):
    stop, probe_ready = threading.Event(), threading.Event()
    health, large, errors = [], [], []
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def probe():
        health_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            probe_ready.set()
            while not stop.is_set():
                body, duration = request(health_opener, origin + "/health")
                assert json.loads(body) == {"ok": True, "fixture": True}
                health.append(duration)
                stop.wait(.005)
        except Exception as exc:
            errors.append(str(exc))

    probe_thread = threading.Thread(target=probe, name="json-fixture-health-probe")
    probe_thread.start()
    assert probe_ready.wait(1)
    try:
        for _ in range(rounds):
            body, duration = request(opener, origin + endpoint)
            large.append(duration)
            assert body == expected_body, "A/B response bytes differ"
            decoded = json.loads(body)
            assert decoded == payload, "Response values/precision differ"
            assert len(decoded["points"]) == len(payload["points"])
            assert len(decoded["intensities"]) == len(payload["points"])
    finally:
        stop.set()
        probe_thread.join(16)
    assert not probe_thread.is_alive(), "Health probe failed to terminate"
    assert not errors, errors
    return {"endpoint": endpoint, "payload_bytes": len(expected_body),
            "sha256": hashlib.sha256(expected_body).hexdigest(),
            "point_count": len(payload["points"]), "rounds": rounds,
            "large_response_ms": statistics_ms(large),
            "concurrent_health_ms": statistics_ms(health), "errors": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=6)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    payload = {"ok": True,
               "points": [[float(i % 200) / 10, float(i % 400) / 20, -2.4] for i in range(60000)],
               "intensities": [.1234] * 60000, "count": 60000}
    expected = json.dumps(payload, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8")
    app = FastAPI(title="Isolated JSON response fixture; not CARLA")

    @app.get("/raw")
    def raw():
        return payload

    @app.get("/prepared")
    def prepared():
        # Exercises the production helper used by synchronous route wrappers.
        return json_response(payload)

    @app.get("/health")
    async def health():
        return Response(b'{"ok":true,"fixture":true}', media_type="application/json")

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                            log_level="critical", access_log=False))
    service_thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]},
                                       daemon=True, name="json-isolation-fixture-server")
    service_thread.start()
    deadline = time.monotonic() + 5
    while not server.started and service_thread.is_alive() and time.monotonic() < deadline:
        time.sleep(.01)
    assert server.started, "Isolated fixture server did not start"
    results = []
    try:
        # Warm both paths once so import/thread-pool startup is not measured.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for endpoint in ("/raw", "/prepared"):
            assert request(opener, origin + endpoint)[0] == expected
        for endpoint in ("/raw", "/prepared"):
            results.append(measure(origin, endpoint, rounds=args.rounds,
                                   payload=payload, expected_body=expected))
    finally:
        server.should_exit = True
        service_thread.join(5)
        listener.close()
    assert not service_thread.is_alive(), "Isolated fixture server failed to stop"
    raw, prepared = results
    ratio = raw["concurrent_health_ms"]["max"] / max(.01, prepared["concurrent_health_ms"]["max"])
    report = {"recorded_at": datetime.now().astimezone().isoformat(),
              "mode": "isolated fixed fixture; no bootstrap import; no real CARLA/backend connection",
              "python": sys.version.split()[0], "port": port,
              "same_response_bytes": True, "same_decoded_values": True,
              "fixture_server_stopped": True,
              "method": "One temporary Uvicorn server thread; sequential large requests and a separate concurrent health-probe client thread; proxies disabled; 5 ms pause between health requests; each path warmed once",
              "limitations": ["Fixture is not a CARLA measurement or full application stress test",
                               "Threaded stdlib JSON still uses the Python GIL; this is not zero-copy or a guarantee of zero event-loop delay",
                               "Latency depends on concurrent host load; no absolute performance threshold or universal speedup is asserted",
                               "Video empty-frame thread-pool starvation and H264 multi-consumer queue behavior remain separate risks outside this test"],
              "observed_max_health_delay_ratio_raw_over_prepared": round(ratio, 2),
              "results": results}
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "json-isolation.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    markdown = f"""# 大 JSON 响应隔离验证

本报告由 `modules/simulation/services/simulation-service/tools/verify_json_isolation.py` 自动生成，记录时间：{report['recorded_at']}。

**全部数据为隔离测试点云，未连接真实 CARLA 或已有后台。** 脚本只导入现有序列化 helper，在随机本地端口启动临时 Uvicorn；测试后服务已退出。

| 路径 | 60000 点响应中位 / 最大 ms | 并发 health 中位 / 最大 ms |
|---|---:|---:|
| dict，由 FastAPI 递归编码 | {raw['large_response_ms']['p50']} / {raw['large_response_ms']['max']} | {raw['concurrent_health_ms']['p50']} / {raw['concurrent_health_ms']['max']} |
| sync worker 内生产 json_response helper | {prepared['large_response_ms']['p50']} / {prepared['large_response_ms']['max']} | {prepared['concurrent_health_ms']['p50']} / {prepared['concurrent_health_ms']['max']} |

两路径各预热一次、正式请求 {args.rounds} 次。单帧 {len(expected):,} 字节，逐轮验证字节完全一致、解码字段/数值一致、点数及强度各 60000。完整样本、SHA-256 与错误列表在 `json-isolation.json`。

重跑：`.venv312/Scripts/python.exe modules/simulation/services/simulation-service/tools/verify_json_isolation.py`。

机制：FastAPI 在线程池执行同步 endpoint 后，普通 dict 会回到事件循环执行 jsonable_encoder。同步 wrapper 内直接返回已构建的 Response 可绕开该递归处理；只设置 response_class 并不能绕开它。

边界：这是固定数据对照，不证明真实 CARLA 帧率或长期稳定性；stdlib JSON 编码仍受 GIL 影响，主机同时负载会影响结果，所以脚本不把某一速度比或延迟阈值写成普适验收。视频无帧时占用 AnyIO 线程槽及 H264 多消费者分食队列仍是独立风险，本轮测试未覆盖或修改它们。
"""
    (OUTPUT / "json-isolation.md").write_text(markdown, encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
