"""Validated traffic rules for CARLA Town10HD_Opt, junction 23.

CARLA's lane topology is used to verify this test junction's road markings.
The fixed policy is enabled only for the exact OpenDRIVE revision we verified.
Right-turn red-light exceptions and other junctions remain unspecified.
"""

from dataclasses import dataclass
from hashlib import sha256
from types import MappingProxyType
from typing import Literal, Mapping


LaneKey = tuple[int, int, int]  # road ID, lane section ID, lane ID
Direction = Literal["left", "right"]

MAP_NAME = "Carla/Maps/Town10HD_Opt"
MAP_SHA256 = "5d883b799f634030af92be1e9d79d107845540ba04338e8c60e095be1aef7be7"


@dataclass(frozen=True)
class TurnPolicy:
    map_name: str
    map_sha256: str
    junction_id: int
    incoming_lanes: Mapping[LaneKey, Direction]
    left_exits: frozenset[LaneKey]
    right_exits: frozenset[LaneKey]
    red_light_movements: frozenset[tuple[LaneKey, Direction]]


def load_turn_policy(native_map) -> TurnPolicy | None:
    """Read the engine map once per world before using this junction policy."""
    try:
        if native_map.name != MAP_NAME:
            return None
        checksum = sha256(native_map.to_opendrive().encode("utf-8")).hexdigest()
    except (AttributeError, OSError, RuntimeError, TypeError, UnicodeError):
        return None
    if checksum != MAP_SHA256:
        return None

    left_entry = (22, 0, 1)
    right_entry = (22, 0, 2)
    return TurnPolicy(
        map_name=MAP_NAME,
        map_sha256=checksum,
        junction_id=23,
        incoming_lanes=MappingProxyType({left_entry: "left", right_entry: "right"}),
        left_exits=frozenset({(6, 0, 1), (6, 0, 2)}),
        right_exits=frozenset({(7, 0, -1), (7, 0, -2)}),
        red_light_movements=frozenset({(left_entry, "left")}),
    )
