"""S1 management API. Importing the entry point never starts a server or opens Run data."""
from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
_SOURCE = (_HERE.parents[3] if len(_HERE.parents) > 3 else None)
if (not (_HERE / "cluster_runtime").is_dir() and _SOURCE is not None
        and _HERE == _SOURCE / "modules/platform/services/platform-api"
        and (_SOURCE / "PRODUCT_SPEC.md").is_file()
        and (_HERE / "run.sh").is_file()):
    sys.path.insert(0, str(_SOURCE))
sys.path.insert(0, str(_HERE))


def main():
    import uvicorn
    from app.main import app

    uvicorn.run(app, host="127.0.0.1", port=8000, workers=1, proxy_headers=False, server_header=False)


if __name__ == "__main__":
    main()
