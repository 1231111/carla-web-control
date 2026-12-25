"""Published in-process module ports; implementation objects keep one identity."""
from importlib import import_module

_PORTS = {'authoring_execution': 'modules.platform.modules.tasks.domain.authoring_execution', 'dynamics_binding': 'modules.platform.modules.tasks.domain.dynamics_binding', 'execution_preflight': 'modules.platform.modules.tasks.domain.execution_preflight', 'fleet_runs': 'modules.platform.modules.tasks.domain.fleet_runs', 'run_repository': 'modules.platform.modules.tasks.infrastructure.run_repository', 'task_domain': 'modules.platform.modules.tasks.domain.task_domain'}


def __getattr__(name):
    if name not in _PORTS:
        raise AttributeError(name)
    return import_module(_PORTS[name])
