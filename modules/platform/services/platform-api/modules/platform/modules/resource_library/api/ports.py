"""Published in-process module ports; implementation objects keep one identity."""
from importlib import import_module

_PORTS = {'actor_asset_frames': 'modules.platform.modules.resource_library.domain.actor_asset_frames', 'actor_asset_reviews': 'modules.platform.modules.resource_library.domain.actor_asset_reviews', 'actor_assets': 'modules.platform.modules.resource_library.domain.actor_assets', 'modeling_binding': 'modules.platform.modules.resource_library.domain.modeling_binding', 'sensor_objects': 'modules.platform.modules.resource_library.domain.sensor_objects'}


def __getattr__(name):
    if name not in _PORTS:
        raise AttributeError(name)
    return import_module(_PORTS[name])
