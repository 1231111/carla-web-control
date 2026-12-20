"""C1 replay service. Always read-only, with one explicit upstream."""
from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
if not (_HERE / "cluster_runtime").is_dir():
    if _HERE.name != "replay-service" or _HERE.parent.name != "services":
        raise RuntimeError("Missing packaged cluster_runtime")
    sys.path.insert(0, str(_HERE.parents[1]))
sys.path.insert(0, str(_HERE))

from cluster_runtime.transport import serve
from replay.api import create_app


if __name__ == "__main__":
    serve(create_app(), default_port=18104)
