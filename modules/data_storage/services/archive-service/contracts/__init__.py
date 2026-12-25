"""Public contract index for the L1 cold archive."""

CONTRACTS = {
    "raw-sensors": "cluster_runtime.raw_contracts",
    "archive-http": "cold_archive.api",
    "archive-storage": "cold_archive.infrastructure",
}

__all__ = ["CONTRACTS"]
