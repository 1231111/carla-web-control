"""Small versioned client for platform modules consuming algorithm snapshots."""
from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import quote


class AlgorithmCenterClientError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class AlgorithmCenterClient:
    def __init__(self, base_url: str, *, token: str | None = None, timeout: float = 2.0):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def resolve_version(self, reference: str) -> dict:
        request = Request(self.base_url + "/internal/v1/algorithm-center/versions/" + quote(reference, safe=""),
                          headers={"Accept": "application/json", **({"Authorization": "Bearer " + self.token} if self.token else {})})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                value = json.loads(response.read(1_048_577))
        except HTTPError as exc:
            raise AlgorithmCenterClientError(exc.code, "algorithm center rejected version reference") from exc
        except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise AlgorithmCenterClientError(503, "algorithm center unavailable") from exc
        if not isinstance(value, dict) or value.get("schemaVersion") != "aw-hil.algorithm-snapshot/1":
            raise AlgorithmCenterClientError(502, "algorithm center returned an unsupported contract")
        snapshot = value.get("snapshot")
        if not isinstance(snapshot, dict) or value.get("reference") != reference:
            raise AlgorithmCenterClientError(502, "algorithm snapshot identity differs from request")
        return value
