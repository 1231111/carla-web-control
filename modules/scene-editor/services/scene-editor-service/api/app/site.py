"""Optional static site wrapper for the scene-editor API.

The API application remains available as ``app.main:app`` for development and
contract tests.  Production can use this wrapper with ``SCENE_EDITOR_STATIC_DIR``
pointing at the built web directory.  Only the editor's three documented SPA
entries fall back to ``index.html``.  API paths and unknown pages never fall
back to a page, which keeps a missing resource or route an explicit 404.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import HTTPException, Request
from starlette.applications import Starlette
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .main import app as api

_SPA_PAGES = ("/", "/canvas-legacy", "/tools", "/roads", "/assets", "/compose", "/compose-standard", "/pipeline", "/workstation", "/modeling")
_STATIC_ROOTS = ("assets", "models", "textures", "backgrounds")


async def static_site(request: Request):
    configured = os.environ.get("SCENE_EDITOR_STATIC_DIR", "").strip()
    if not configured or not Path(configured).is_absolute():
        raise HTTPException(404, "scene editor static site is not configured")
    filename = "index.html"
    if "asset" in request.path_params:
        # Validate the decoded URL before OS normalization, including on Windows.
        filename = request.scope["path"].lstrip("/")
        if (any(not part or part.startswith(".") for part in filename.split("/"))
                or any(ch in filename for ch in ("\\", ":", "\0"))):
            raise HTTPException(404, "scene editor resource not found")
    files = StaticFiles(directory=configured, check_dir=False, follow_symlink=False)
    response = await files.get_response(filename, request.scope)
    # Always revalidate stable filenames on upgrade, including index.html.
    response.headers["Cache-Control"] = "no-cache"
    return response


# Keep development API routing isolated. Unknown requests retain the API's
# original status and methods, including 405 for a known POST-only route.
@asynccontextmanager
async def lifespan(_app):
    # Starlette mounts do not propagate a child application's lifespan.
    # The production wrapper must own the same coordinator startup/shutdown.
    async with api.router.lifespan_context(api):
        yield


app = Starlette(lifespan=lifespan, routes=[
    *(Route(path, static_site) for path in _SPA_PAGES),
    *(Route(f"/{root}/{{asset:path}}", static_site) for root in _STATIC_ROOTS),
    Mount("/", app=api),
])
