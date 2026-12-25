"""Published in-process module ports; implementation objects keep one identity."""
from importlib import import_module

_PORTS = {'carla_run_archive': 'modules.data_storage.modules.replay.domain.carla_run_archive', 'replay_store': 'modules.data_storage.modules.replay.infrastructure.replay_store'}


def __getattr__(name):
    if name not in _PORTS:
        raise AttributeError(name)
    return import_module(_PORTS[name])
