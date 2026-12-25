"""Explicit source-checkout locations; extracted releases use only local code."""
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
FEATURE = 'simulation'


def checkout_root():
    if not (PROJECT / ".source-checkout").is_file():
        return None
    root = PROJECT.parents[3]
    expected = root / "modules" / FEATURE / "services" / PROJECT.name
    if (PROJECT != expected or not (root / "PRODUCT_SPEC.md").is_file()
            or not (root / "deploy/cluster/package_service.py").is_file()):
        return None
    return root


def shared_root():
    local = PROJECT / "cluster_runtime"
    if local.is_dir():
        return local
    root = checkout_root()
    if root is None:
        raise RuntimeError("Missing packaged cluster_runtime")
    return root / "cluster_runtime"


def default_data_dir():
    """State belongs to this service in both source checkouts and flat releases."""
    return PROJECT / "data"
