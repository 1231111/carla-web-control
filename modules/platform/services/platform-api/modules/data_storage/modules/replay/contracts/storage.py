"""Existing module contract declarations, preserved during ownership migration."""
from typing import Protocol

REPLAY_FILE_FORMAT = "aw-hil-replay-file"

REPLAY_FILE_FORMAT_VERSION = 1

class ReplayStore(Protocol):
    """回放记录存储抽象（P12 ScenarioStorage 的同款思路）。"""

    def save(self, record: dict) -> None: ...

    def load(self, run_id: str) -> dict: ...

    def list(self) -> list[dict]: ...

    def delete(self, run_id: str) -> bool: ...

