"""Published in-process module ports; implementation objects keep one identity."""
from importlib import import_module

_PORTS = {'capability_registry': 'modules.simulation.domain.capability_registry', 'carla_collision_evidence': 'modules.simulation.domain.carla_collision_evidence', 'checkpoint_timing': 'modules.simulation.domain.checkpoint_timing', 'dynamics_evidence': 'modules.simulation.domain.dynamics_evidence', 'run_traffic': 'modules.simulation.domain.run_traffic', 'sensor_fault_evidence': 'modules.simulation.domain.sensor_fault_evidence', 'simulation': 'modules.simulation.domain.simulation'}


def __getattr__(name):
    if name not in _PORTS:
        raise AttributeError(name)
    return import_module(_PORTS[name])
