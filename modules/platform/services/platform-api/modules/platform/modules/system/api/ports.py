"""Published in-process module ports; implementation objects keep one identity."""
from importlib import import_module

_PORTS = {'management_store': 'modules.platform.modules.system.infrastructure.management_store', 'run_access': 'modules.platform.modules.system.domain.run_access'}


def __getattr__(name):
    if name not in _PORTS:
        raise AttributeError(name)
    return import_module(_PORTS[name])
