"""Existing local launchers retain their data directory and start only the S1 gateway."""
import os
from pathlib import Path
import sys

_here = Path(__file__).resolve().parent
os.environ.setdefault("AISTAR_DATA_DIR", str(_here / "data"))
sys.path.insert(0, str(_here.parent / "services/simulation-service"))
from bootstrap import app

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8001, reload=False)
