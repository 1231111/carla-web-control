"""Public contract index for the algorithm runtime.

Algorithm input/output schemas are versioned in ``cluster_runtime`` and are
only referenced here. Keeping this index local makes the service boundary
discoverable without creating a second copy of the shared protocol.
"""

CONTRACTS = {
    "braking": "cluster_runtime.braking_contract",
    "camera": "cluster_runtime.camera_wire",
    "camera-geometry": "cluster_runtime.camera_geometry",
}

__all__ = ["CONTRACTS"]
