"""Published in-process module ports; implementation objects keep one identity."""
from importlib import import_module

_PORTS = {'carla_wal': 'modules.data_storage.modules.data_center.infrastructure.carla_wal'}


def __getattr__(name):
    if name not in _PORTS:
        raise AttributeError(name)
    return import_module(_PORTS[name])
