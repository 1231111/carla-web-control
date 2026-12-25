"""Read-only monitoring contract. Missing GPU measurements remain null."""
from typing import TypedDict


class NodeMonitoring(TypedDict):
    cpuCount: int | None
    memTotalMB: int | None
    memAvailableMB: int | None


class ResourceMonitoring(TypedDict):
    node: NodeMonitoring
    engine: dict
    queue: dict
    gpu: dict
