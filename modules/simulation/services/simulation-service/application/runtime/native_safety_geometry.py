"""Simulation import surface for shared pure safety geometry helpers."""
from cluster_runtime.safety_observation import (GEOMETRY_OVERLAP_VERSION,
    GEOMETRY_VERSION, native_obb, obb_overlap_3d, validate_geometry_observation,
    geometric_collision_count, dual_path_collision_status)

__all__ = ["GEOMETRY_OVERLAP_VERSION", "GEOMETRY_VERSION", "native_obb",
           "obb_overlap_3d", "validate_geometry_observation",
           "geometric_collision_count", "dual_path_collision_status"]
