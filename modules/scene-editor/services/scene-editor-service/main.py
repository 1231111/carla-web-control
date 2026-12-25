"""Independent scene-editor process entry. Importing it starts no listener."""
from pathlib import Path
import os
import sys


HERE = Path(__file__).resolve().parent


def main():
    sys.path.insert(0, str(HERE / "api"))
    os.environ.setdefault("SCENE_EDITOR_STATIC_DIR", str(HERE / "web/dist"))
    import uvicorn
    from app.site import app
    uvicorn.run(app, host=os.environ.get("AW_HIL_BIND_HOST", "127.0.0.1"),
                port=int(os.environ.get("AW_HIL_BIND_PORT", "8010")),
                workers=1, proxy_headers=False, server_header=False)


if __name__ == "__main__":
    main()
