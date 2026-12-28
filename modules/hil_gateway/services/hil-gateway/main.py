"""Independent HIL gateway; importing starts no listener or device."""
from pathlib import Path
import os
import sys

HERE=Path(__file__).resolve().parent
local=HERE/'cluster_runtime'
if local.is_dir():sys.path.insert(0,str(HERE))
elif (HERE/'.source-checkout').is_file():sys.path.insert(0,str(HERE.parents[3]))
else:raise RuntimeError('Missing packaged cluster_runtime')
if not __package__:
    import types
    name='_aw_hil_gateway_service'
    module=types.ModuleType(name);module.__path__=[str(HERE)];sys.modules.setdefault(name,module);__package__=name
from .application.devices import HilDevices
from .api.devices import add_device_routes
from cluster_runtime.transport import service_app,serve,token_from_env

def create_app(token,*,devices=None):
    app=service_app('hil-gateway',token)
    manager=devices if devices is not None else HilDevices(Path(os.getenv('AW_HIL_DEVICE_DIR',str(HERE/'data'))))
    add_device_routes(app,manager)
    return app

if __name__=='__main__':serve(create_app(token_from_env('AW_HIL_HIL_TOKEN_FILE')),default_port=18107)
