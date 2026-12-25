from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, TypeVar


T = TypeVar("T")


@dataclass(frozen=True)
class AppResult(Generic[T]):
    """应用服务统一返回结果。

    接口层可以直接把它转换成 JSON，不需要理解底层基础设施异常。
    """

    ok: bool
    value: T | None = None
    error: str | None = None

    @classmethod
    def success(cls, value: T | None = None) -> "AppResult[T]":
        return cls(ok=True, value=value)

    @classmethod
    def failure(cls, error: str) -> "AppResult[T]":
        return cls(ok=False, error=error)
