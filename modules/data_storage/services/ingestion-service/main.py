"""Start only the C1 ingestion process, from source or its extracted release."""
import os
from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
def _process_layout():
    import importlib.util
    _spec = importlib.util.spec_from_file_location('_aw_ingestion_service_layout', Path(__file__).resolve().parent / "source_layout.py")
    _module = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_module)
    return _module


sys.path.insert(0, str(_process_layout().shared_root().parent))
sys.path.insert(0, str(_HERE))


from cluster_runtime.data_http import own_directory
from cluster_runtime.transport import serve, token_from_env
from ingestion.api import create_app


def main():
    directory = os.environ.get("AW_HIL_INGEST_DIR", "").strip()
    if not directory:
        raise SystemExit("AW_HIL_INGEST_DIR is required")
    app = create_app(directory, token_from_env("AW_HIL_INGEST_TOKEN_FILE"),
                     token_from_env("AW_HIL_INGEST_READ_TOKEN_FILE"))
    with own_directory(directory, "ingest"):
        serve(app, default_port=18103)


if __name__ == "__main__":
    main()
