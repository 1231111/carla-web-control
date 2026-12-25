"""Published in-process module ports; implementation objects keep one identity."""
from importlib import import_module

_PORTS = {'authoring_document_v1': 'modules.platform.modules.scenarios.domain.authoring_document_v1', 'scenario_fields': 'modules.platform.modules.scenarios.domain.scenario_fields', 'standard_scene_files': 'modules.platform.modules.scenarios.domain.standard_scene_files'}


def __getattr__(name):
    if name not in _PORTS:
        raise AttributeError(name)
    return import_module(_PORTS[name])
