"""Single writer and direct loopback TCP only. Never trust forwarded peer addresses."""
import os

import uvicorn

from .api import create_app


if __name__ == "__main__":
    uvicorn.run(create_app(), host="127.0.0.1", port=int(os.getenv("AW_CLOUD_PORT", "18085")),
                proxy_headers=False, workers=1, server_header=False, ws="none", limit_concurrency=64)
