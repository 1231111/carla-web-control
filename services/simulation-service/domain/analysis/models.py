from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Metric:
    name: str
    value: float
    unit: str = ""


@dataclass(frozen=True)
class AnalysisResult:
    result_id: str
    metrics: tuple[Metric, ...]
    conclusion: str


