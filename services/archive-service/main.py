"""Start the standalone L1 archive server with its own certificates and private disk."""
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if not (HERE / "cluster_runtime").is_dir():
    if HERE.name != "archive-service" or HERE.parent.name != "services":
        raise RuntimeError("Missing packaged cluster_runtime")
    sys.path.insert(0, str(HERE.parents[1]))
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
    with own_directory(root, "archive"):
        serve(create_app(root, token, read_token), default_port=18106)


if __name__ == "__main__":
    main()
