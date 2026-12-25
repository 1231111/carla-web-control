"""Legacy entry points for the native dynamics transaction.

The implementation lives in ``native_dynamics`` (v1 mass archives and v2
sparse dynamics params). These names are kept so existing imports and the
``aw-hil.native-mass/1`` archive keep working unchanged.
"""
from __future__ import annotations

from .native_dynamics import NativeDynamics, prepare_dynamics


def prepare_mass(binding, payload, ego):
    return prepare_dynamics(binding, payload, ego)


class NativeMass(NativeDynamics):
    def __init__(self, row, before, target, blueprint):
        super().__init__(row, before, {"massKg": target}, blueprint,
                         schema_version="aw-hil.native-mass/1")
