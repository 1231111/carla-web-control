"""Start the standalone L1 archive server with its own certificates and private disk."""
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
def _process_layout():
    import importlib.util
    _spec = importlib.util.spec_from_file_location('_aw_archive_service_layout', Path(__file__).resolve().parent / "source_layout.py")
    _module = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_module)
    return _module


sys.path.insert(0, str(_process_layout().shared_root().parent))
sys.path.insert(0, str(HERE))


from cluster_runtime.data_http import own_directory
from cluster_runtime.transport import serve, token_from_env
from cold_archive.api import create_app


def main():
    root = Path(os.environ["AW_HIL_ARCHIVE_DIR"])
    if not root.is_absolute():
        raise ValueError("AW_HIL_ARCHIVE_DIR must name an absolute private directory")
    token = token_from_env("AW_HIL_ARCHIVE_TOKEN_FILE")
    read_token = token_from_env("AW_HIL_ARCHIVE_READ_TOKEN_FILE")
    sensor_token = token_from_env("AW_HIL_ARCHIVE_SENSOR_TOKEN_FILE") if os.environ.get("AW_HIL_ARCHIVE_SENSOR_TOKEN_FILE") else None
    with own_directory(root, "archive"):
        serve(create_app(root, token, read_token,sensor_token=sensor_token), default_port=18106)


if __name__ == "__main__":
    main()
