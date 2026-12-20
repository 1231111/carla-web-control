"""Bind one tier and one upstream read credential for the lifetime of the process."""
import hmac
import os

from cluster_runtime.archive_reader import RemoteArchiveReader
from cluster_runtime.transport import Endpoint, token_from_env


def configured_reader():
    source = os.environ.get("AW_HIL_REPLAY_TIER", "ingest")
    if source not in ("ingest", "archive"):
        raise ValueError("Expected replay tier ingest or archive")
    token = token_from_env("AW_HIL_REPLAY_TOKEN_FILE")
    if hmac.compare_digest(token, token_from_env("AW_HIL_REPLAY_SOURCE_TOKEN_FILE")):
        raise ValueError("Independent replay and upstream credentials required")
    reader = RemoteArchiveReader(Endpoint.from_env("AW_HIL_REPLAY_SOURCE"), source)
    return token, reader
