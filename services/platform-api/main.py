"""S1 management API. Importing the entry point never starts a server or opens Run data."""
from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
if not (_HERE / "cluster_runtime").is_dir():
    sys.path.insert(0, str(_HERE.parents[1]))
sys.path.insert(0, str(_HERE))


def main():
    import uvicorn
    from app.main import app

    uvicorn.run(app, host="127.0.0.1", port=8000, workers=1, proxy_headers=False, server_header=False)


if __name__ == "__main__":
    main()
