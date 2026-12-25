"""Run the I1 algorithm service as its own HTTPS process."""
import os
from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
def _process_layout():
    import importlib.util
    _spec = importlib.util.spec_from_file_location('_aw_algorithm_service_layout', Path(__file__).resolve().parent / "source_layout.py")
    _module = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_module)
    return _module


sys.path.insert(0, str(_process_layout().shared_root().parent))
if not __package__ and not (_HERE / "cluster_runtime").is_dir():
    import types
    _package_name = "_aw_hil_algorithm_service"
    _package = sys.modules.get(_package_name)
    if _package is None:
        _package = types.ModuleType(_package_name)
        _package.__path__ = [str(_HERE)]
        sys.modules[_package_name] = _package
    __package__ = _package_name

if __package__:
    from .api.braking import add_braking_route
    from .api.camera import add_camera_routes
    from .application.inference.braking import infer
    from .application.inference.camera import CameraInference
    from .domain.control.braking import brake_request
    from .infrastructure.camera_process import CameraProcess
else:
    # A standalone release contains these packages beside main.py.
    from api.braking import add_braking_route
    from api.camera import add_camera_routes
    from application.inference.braking import infer
    from application.inference.camera import CameraInference
    from domain.control.braking import brake_request
    from infrastructure.camera_process import CameraProcess

from cluster_runtime.camera_profiles import get_model_profile, validate_intra_op_threads
from cluster_runtime.grpc_frame import start_algorithm_server_from_env
from cluster_runtime.transport import serve, service_app, token_from_env


def decide(payload):
    return infer(payload, brake_request)


def create_app(token):
    app = service_app("algorithm-runtime", token)
    add_braking_route(app, decide)
    profile = get_model_profile(os.getenv("AISTAR_CAMERA_MODEL", "yolox_s"))
    threads = validate_intra_op_threads(int(os.getenv("AISTAR_CAMERA_INTRA_THREADS", "4")))
    add_camera_routes(app, CameraInference(CameraProcess(profile, threads)))
    return app


if __name__ == "__main__":
    start_algorithm_server_from_env()
    serve(create_app(token_from_env("AW_HIL_ALGORITHM_TOKEN_FILE")), default_port=18101)
