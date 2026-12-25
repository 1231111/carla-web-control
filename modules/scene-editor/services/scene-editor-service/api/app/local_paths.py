"""Source-checkout compatibility for existing machine state, never parent plugins.

Release packages omit .source-checkout. Their state and dependencies therefore
resolve within the extracted service only, even when nested under a checkout.
"""
from __future__ import annotations

from pathlib import Path


SERVICE_ROOT = Path(__file__).resolve().parents[2]


def legacy_checkout_root(service_root: Path = SERVICE_ROOT) -> Path | None:
    if (service_root.name != "scene-editor-service" or service_root.parent.name != "services"
            or service_root.parent.parent.name != "scene-editor"
            or service_root.parent.parent.parent.name != "modules"
            or not (service_root / ".source-checkout").is_file()):
        return None
    source = service_root.parents[3]
    if not (source / "PRODUCT_SPEC.md").is_file() or not (source / "modules/platform/services/platform-api/run.sh").is_file():
        return None
    return source / "modules/scene-editor"


def machine_file(name: str) -> Path:
    """Preserve only the two explicitly known pre-migration machine locations."""
    if name not in {".modeling", ".local-tools.json"}:
        raise ValueError("unsupported machine-local path")
    legacy = legacy_checkout_root()
    if legacy is not None and (legacy / name).exists():
        return legacy / name
    return SERVICE_ROOT / name
