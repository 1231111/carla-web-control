"""Run the I1 algorithm service as its own HTTPS process."""
import os
from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
if not __package__ and not (_HERE / "cluster_runtime").is_dir():
    if _HERE.name != "algorithm-service" or _HERE.parent.name != "services":
        raise RuntimeError("Missing packaged cluster_runtime")
    # Source checkout. Resolve siblings by package to avoid the gateway's
    # top-level application and domain packages in a shared test process.
    sys.path.insert(0, str(_HERE.parents[1]))
    __package__ = "services.algorithm-service"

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
