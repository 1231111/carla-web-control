"""Public contract index for raw sensor ingestion.

The v1 packet and manifest types are owned by ``cluster_runtime.raw_contracts``;
ingestion adds admission and persistence rules in its domain/application code.
"""

CONTRACTS = {
    "raw-sensors": "cluster_runtime.raw_contracts",
    "archive-ingest": "ingestion.domain",
}

__all__ = ["CONTRACTS"]
