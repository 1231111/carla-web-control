"""Preserve legacy Python imports while modules own the implementations."""
from importlib import import_module
import sys


def alias_legacy(legacy_name: str, canonical_name: str):
    """Both names resolve to one object, including patches and module state."""
    module = import_module(canonical_name)
    sys.modules[legacy_name] = module
    return module
