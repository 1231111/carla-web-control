"""I1 mTLS entry point for signed four-VUT scheduling, without test injection."""
from pathlib import Path
import sys

from .api import create_app


def main():
    directory = Path(__file__).resolve().parent.parent
    import importlib.util
    spec = importlib.util.spec_from_file_location("_aw_cloud_layout", directory / "source_layout.py")
    layout = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(layout)
    sys.path.insert(0, str(layout.shared_root().parent))
    from cluster_runtime.transport import serve
    serve(create_app(cluster=True), default_port=18102)


if __name__ == "__main__":
    main()
