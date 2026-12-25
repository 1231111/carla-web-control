"""C1 replay service. Always read-only, with one explicit upstream."""
from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
def _process_layout():
    import importlib.util
    _spec = importlib.util.spec_from_file_location('_aw_replay_service_layout', Path(__file__).resolve().parent / "source_layout.py")
    _module = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_module)
    return _module


sys.path.insert(0, str(_process_layout().shared_root().parent))
sys.path.insert(0, str(_HERE))


from cluster_runtime.transport import serve
from replay.api import create_app


if __name__ == "__main__":
    serve(create_app(), default_port=18104)
