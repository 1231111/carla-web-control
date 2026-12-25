"""Public contract index for read-only replay."""

CONTRACTS = {
    "raw-sensors": "cluster_runtime.raw_contracts",
    "replay-http": "cluster_runtime.data_http",
}

__all__ = ["CONTRACTS"]
