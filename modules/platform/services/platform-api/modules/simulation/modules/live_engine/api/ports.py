"""Published in-process module ports; implementation objects keep one identity."""
from importlib import import_module

_PORTS = {'carla_adapter': 'modules.simulation.modules.live_engine.domain.carla_adapter', 'emergency_stop': 'modules.simulation.modules.live_engine.domain.emergency_stop', 'engine_gateway': 'modules.simulation.modules.live_engine.domain.engine_gateway', 'gateway_execution': 'modules.simulation.modules.live_engine.domain.gateway_execution'}


def __getattr__(name):
    if name not in _PORTS:
        raise AttributeError(name)
    return import_module(_PORTS[name])
