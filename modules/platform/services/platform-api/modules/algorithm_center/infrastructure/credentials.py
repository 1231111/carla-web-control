"""Read the existing service credential configuration without logging secrets."""
from __future__ import annotations

import os
from pathlib import Path


def service_token() -> str:
    path = os.environ.get("AW_HIL_ALGORITHM_CENTER_TOKEN_FILE")
    if not path:
        return os.environ.get("AW_HIL_ALGORITHM_CENTER_TOKEN", "")
    try:
        with Path(path).open("rb") as stream:
            value = stream.read(16385)
        if len(value) > 16384:
            return ""
        return value.decode("utf-8").strip()
    except (OSError, UnicodeError):
        return ""
