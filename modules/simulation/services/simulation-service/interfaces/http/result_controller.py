from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from typing import Callable

from fastapi import APIRouter
from fastapi.responses import Response


router = APIRouter(prefix="/api", tags=["测试结果"])


@dataclass
class ResultControllerDependencies:
    """测试结果控制器依赖。"""

    report_json: Callable[[], dict]
    get_event_log: Callable[[], list[dict]]


result_controller_dependencies: ResultControllerDependencies | None = None


def configure_dependencies(value: ResultControllerDependencies):
    """由启动入口注入测试结果依赖。"""

    global result_controller_dependencies
    result_controller_dependencies = value


def require_result_controller_dependencies() -> ResultControllerDependencies:
    if result_controller_dependencies is None:
        raise RuntimeError("测试结果控制器依赖未初始化")
    return result_controller_dependencies


@router.get("/report.json")
def report_json():
    return require_result_controller_dependencies().report_json()


@router.get("/report.csv")
def report_csv():
    output_buffer = io.StringIO()
    writer = csv.writer(output_buffer)
    writer.writerow(["time", "kind", "message"])
    for event in require_result_controller_dependencies().get_event_log():
        writer.writerow([event["time"], event["kind"], event["message"]])
    return Response(content=output_buffer.getvalue(), media_type="text/csv; charset=utf-8")
