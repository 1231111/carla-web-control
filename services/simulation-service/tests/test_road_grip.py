import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from application.runtime.road_grip import apply_road_mu, equivalent_multiplier

class Wheel:
    def __init__(self, value): self.friction_force_multiplier = value
class Physics:
    def __init__(self): self.wheels = [Wheel(2.0), Wheel(2.0), Wheel(1.7), Wheel(1.7)]
class Actor:
    def __init__(self): self.physics = Physics()
    def get_physics_control(self): return self.physics
    def apply_physics_control(self, physics): self.physics = physics

def test_equivalence_formula():
    assert equivalent_multiplier(2.0, 0.8) == 2.0
    assert equivalent_multiplier(2.0, 0.4) == 1.0
    assert equivalent_multiplier(2.0, 0.2) == 0.5

def test_apply_writes_and_reads_back_per_wheel():
    actor = Actor()
    receipt = apply_road_mu(actor, 0.4)
    assert receipt["applied"] and receipt["state"] == "applied-equivalent"
    assert [w["targetMultiplier"] for w in receipt["wheels"]] == [1.0, 1.0, 0.85, 0.85]
    assert all(w["matched"] for w in receipt["wheels"])
    assert actor.physics.wheels[0].friction_force_multiplier == 1.0

def test_invalid_mu_not_applied():
    receipt = apply_road_mu(Actor(), 2.0)
    assert not receipt["applied"] and receipt["state"] == "invalid-mu"
