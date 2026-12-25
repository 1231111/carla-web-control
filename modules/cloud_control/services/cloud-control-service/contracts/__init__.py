"""Public contract index for cloud-control.

The canonical signed BSM, ACK and fault protocol lives in
``aw_cloud_control.protocol``. This module only exposes its discovery name.
"""

CONTRACTS = {"cloud-control": "aw_cloud_control.protocol"}

__all__ = ["CONTRACTS"]
