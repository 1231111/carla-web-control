"""Published in-process module ports; implementation objects keep one identity."""
from importlib import import_module

_PORTS = {'braking_contract': 'modules.algorithm_center.domain.braking_contract', 'catalog': 'modules.algorithm_center.domain.catalog', 'catalog_application': 'modules.algorithm_center.application.catalog', 'process_contract': 'modules.algorithm_center.domain.process_contract', 'sensor_rest_contract': 'modules.algorithm_center.domain.sensor_rest_contract'}


def __getattr__(name):
    if name not in _PORTS:
        raise AttributeError(name)
    return import_module(_PORTS[name])
