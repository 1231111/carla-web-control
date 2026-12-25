"""Prepare and check the independent local scene editor without controlling its world."""
from __future__ import annotations

import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.parse import unquote, urljoin, urlsplit

try:
    from . import platform_services as platform
except ImportError:
    import platform_services as platform

SCENE_EDITOR = "http://127.0.0.1:8010"
CONTRACT = "aw-hil.scene-editor/1"


def scene_editor_spec(root: Path):
    module = (root / "modules/scene-editor/services/scene-editor-service").resolve()
    return ([str(_interpreter(module)), "-I", "-B", "-m", "uvicorn",
             "app.site:app", "--app-dir", ".", "--host", "127.0.0.1", "--port", "8010",
             "--workers", "1"], module / "api", {
                 "PLATFORM_API_URL": platform.MANAGEMENT,
                 "SCENE_EDITOR_STATIC_DIR": str(module / "web/dist"),
             })


def _interpreter(module: Path):
    """Do not relocate a virtualenv; reuse only the fixed source-checkout one."""
    own = module / ".venv/Scripts/python.exe"
    if own.is_file():
        return own
    if (module / ".source-checkout").is_file() and module.parent.name == "services" and module.parent.parent.name == "scene-editor":
        old = module.parent.parent / ".venv/Scripts/python.exe"
        if old.is_file():
            return old
    return own


def _dependencies_ready(module: Path):
    python = _interpreter(module)
    node = shutil.which("node.exe") or shutil.which("node")
    if not python.is_file() or not node:
        return False
    probes = [([str(python), "-I", "-B", "-c", "import fastapi, uvicorn, httpx, pydantic"], module),
              ([node, "-e", "for (const name of ['vite','typescript','vue','@vitejs/plugin-vue',"
                "'vue-tsc/bin/vue-tsc.js','@aw-hil/editor-foundation/theme/tokens.css']) require.resolve(name)"],
               module / "web")]
    return all(subprocess.run(command, cwd=cwd, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=30).returncode == 0
               for command, cwd in probes)


def _digest(module: Path, paths):
    digest = hashlib.sha256()
    for path in sorted(set(paths)):
        digest.update(path.relative_to(module).as_posix().encode("utf-8") + b"\0")
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        digest.update(b"\0")
    return digest.hexdigest()


def _fingerprints(module: Path):
    dependencies = [module / name for name in ("web/package.json", "web/package-lock.json",
        "api/requirements.txt", "api/requirements.lock", "api/requirements-dev.lock")]
    dependencies.extend(path for path in (module / "vendor").rglob("*") if path.is_file())
    sources = list(dependencies) + [module / "tools/editor.py"]
    sources.extend(path for tree in ("web/src", "web/public")
                   for path in (module / tree).rglob("*") if path.is_file())
    sources.extend(path for path in (module / "web").iterdir()
                   if path.is_file() and (path.suffix in (".ts", ".json", ".html") or path.name.startswith(".env")))
    return _digest(module, sources), _digest(module, dependencies)


def prepare(root: Path, python: Path, state_dir: Path, rebuild=False):
    """Return whether a build ran; preserve the previous static release for rollback."""
    expected_module = root.resolve() / "modules/scene-editor/services/scene-editor-service"
    module = expected_module.resolve(strict=True)
    if module != expected_module:
        raise RuntimeError("Scene editor module must stay inside this workspace")
    dist = module / "web/dist"
    if dist.is_symlink() or dist.resolve() != module / "web/dist":
        raise RuntimeError("Scene editor dist must be a real directory inside this workspace")
    state_dir = state_dir.resolve()
    state_dir.mkdir(parents=True, exist_ok=True)
    workspace = hashlib.sha256(os.path.normcase(str(root.resolve())).encode("utf-8")).hexdigest()[:20]
    marker = state_dir / ("scene-editor-" + workspace + ".json")
    try:
        previous = json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else {}
    except (ValueError, OSError):
        previous = {}
    if not isinstance(previous, dict):
        previous = {}
    source_digest, dependency_digest = _fingerprints(module)
    changed_locks = previous.get("dependencies") not in (None, dependency_digest)
    install = changed_locks or not _dependencies_ready(module)
    environment = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    command = [str(python), "-I", "-B", str(module / "tools/editor.py")]
    if install:
        print("[scene-editor] Installing locked dependencies ...", flush=True)
        subprocess.run(command + ["install", "--dev"], cwd=module, env=environment, check=True, timeout=1800)
        if not _dependencies_ready(module):
            raise RuntimeError("Scene editor dependencies remain unavailable after install")
    if not (rebuild or install or not _local_dist_ready(dist)
            or previous.get("source") != source_digest or previous.get("dependencies") != dependency_digest):
        return False
    backup = None
    if dist.exists():
        parent = state_dir / "scene-editor-backups"
        if parent.resolve() != parent:
            raise RuntimeError("Scene editor backup directory must stay inside launcher state")
        parent.mkdir(exist_ok=True)
        backup = Path(tempfile.mkdtemp(prefix=workspace + "-", dir=parent)) / "dist"
        shutil.copytree(dist, backup)
        print(f"[scene-editor] Previous build saved: {backup}", flush=True)
    print("[scene-editor] Checking vendor, types and building ...", flush=True)
    try:
        subprocess.run(command + ["build"], cwd=module, env=environment, check=True, timeout=1800)
        if not _local_dist_ready(dist):
            raise RuntimeError("Scene editor build did not produce a complete web/dist entry and assets")
        if _fingerprints(module) != (source_digest, dependency_digest):
            raise RuntimeError("Scene editor inputs changed during build; retry startup")
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        if backup:
            if dist.is_symlink() or dist.resolve() != module / "web/dist":
                raise RuntimeError(f"Cannot safely restore scene editor; backup: {backup}") from error
            if dist.exists():
                shutil.rmtree(dist)
            shutil.copytree(backup, dist)
            print(f"[scene-editor] Restored previous build; backup retained: {backup}", flush=True)
        raise
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=state_dir,
                                     prefix=marker.stem + "-", suffix=".tmp", delete=False) as staged:
        temporary = Path(staged.name)
        json.dump({"source": source_digest, "dependencies": dependency_digest}, staged)
    try:
        temporary.replace(marker)
    finally:
        temporary.unlink(missing_ok=True)
    return True


class _Entries(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts, self.styles = [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and attrs.get("type") == "module" and attrs.get("src"):
            self.scripts.append(attrs["src"])
        if tag == "link" and "stylesheet" in attrs.get("rel", "").split() and attrs.get("href"):
            self.styles.append(attrs["href"])


def _local_dist_ready(dist):
    try:
        entries = _Entries()
        entries.feed((dist / "index.html").read_text(encoding="utf-8"))
        assets = dist.resolve() / "assets"
        if (not entries.scripts or not entries.styles or len(entries.scripts + entries.styles) > 16
                or assets.resolve() != assets):
            return False
        for reference in entries.scripts + entries.styles:
            url = urlsplit(urljoin(SCENE_EDITOR + "/compose", reference))
            path = unquote(url.path)
            if (url.scheme + "://" + url.netloc != SCENE_EDITOR or url.fragment
                    or not path.startswith("/assets/") or "\\" in path or ":" in path):
                return False
            file = (dist / path.lstrip("/")).resolve()
            if not file.is_relative_to(assets) or not file.is_file():
                return False
        return True
    except (OSError, UnicodeError, ValueError):
        return False


def ready(origin=SCENE_EDITOR, *, root=None):
    health = platform._request(origin, "/health") or {}
    contract = platform._request(origin, "/api/v1/scene-editor/contract") or {}
    if (health.get("status") != "ok" or health.get("contract") != CONTRACT
            or health.get("upstream") != platform.MANAGEMENT or contract.get("contract") != CONTRACT
            or contract.get("scenarioSource") != "platform-api"):
        return False
    page = platform._request(origin, "/compose", html=True)
    if not isinstance(page, str):
        return False
    entries = _Entries()
    entries.feed(page)
    if root is not None:
        try:
            expected = _Entries()
            expected.feed((root / "modules/scene-editor/services/scene-editor-service/web/dist/index.html").read_text(encoding="utf-8"))
        except (OSError, UnicodeError):
            return False
        if (sorted(entries.scripts), sorted(entries.styles)) != (sorted(expected.scripts), sorted(expected.styles)):
            return False
    resources = entries.scripts + entries.styles
    if not entries.scripts or not entries.styles or len(resources) > 16:
        return False
    base = urlsplit(origin)
    for reference in resources:
        url = urlsplit(urljoin(origin + "/compose", reference))
        if ((url.scheme, url.netloc) != (base.scheme, base.netloc) or url.fragment
                or url.username or url.password or not url.path.startswith("/assets/")):
            return False
        path = url.path + ("?" + url.query if url.query else "")
        if not platform._request(origin, path, text=True, limit=4 * 1024 * 1024):
            return False
    return True
