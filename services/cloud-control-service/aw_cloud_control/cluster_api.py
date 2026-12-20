"""I1 mTLS entry point for signed four-VUT scheduling, without test injection."""
from pathlib import Path
import sys

from .api import create_app


def main():
    directory = Path(__file__).resolve().parent.parent
    if not (directory / "cluster_runtime").is_dir():
        if directory.name != "cloud-control-service" or directory.parent.name != "services":
            raise RuntimeError("Missing packaged cluster_runtime")
        sys.path.insert(0, str(directory.parent.parent))
    from cluster_runtime.transport import serve
    serve(create_app(cluster=True), default_port=18102)


if __name__ == "__main__":
    main()
