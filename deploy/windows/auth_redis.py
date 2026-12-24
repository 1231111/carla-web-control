"""Keep the required local Redis identity store reachable for start_all."""
from __future__ import annotations

from urllib.parse import unquote, urlsplit
import ssl
import shutil
import os
import socket
import subprocess
import time
from pathlib import Path

DEFAULT_URL = "redis://127.0.0.1:6379/1"


def configured_url():
    return os.environ.get("AW_HIL_AUTH_REDIS_URL", DEFAULT_URL).strip() or DEFAULT_URL


def _endpoint(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ("redis", "rediss") or not parsed.hostname:
        raise RuntimeError("Redis identity-store URL is invalid")
    if parsed.hostname.lower() not in ("localhost", "127.0.0.1", "::1") and parsed.scheme != "rediss":
        raise RuntimeError("Remote Redis must use certificate-verified TLS")
    port = parsed.port or 6379
    username = unquote(parsed.username) if parsed.username else None
    password = unquote(parsed.password) if parsed.password else None
    return parsed, port, username, password


def _resp(*parts):
    data = [f"*{len(parts)}\r\n".encode("ascii")]
    for part in parts:
        raw = str(part).encode("utf-8")
        data.extend((f"${len(raw)}\r\n".encode("ascii"), raw, b"\r\n"))
    return b"".join(data)


def ready(url=DEFAULT_URL, timeout=1.0):
    parsed, port, username, password = _endpoint(url)
    try:
        with socket.create_connection((parsed.hostname, port), timeout=timeout) as raw:
            if parsed.scheme == "rediss":
                with ssl.create_default_context().wrap_socket(raw, server_hostname=parsed.hostname) as connection:
                    return _ping(connection, username, password)
            return _ping(raw, username, password)
    except OSError:
        return False


def _ping(connection, username, password):
    def read_line():
        output = bytearray()
        while len(output) < 256 and not output.endswith(b"\r\n"):
            chunk = connection.recv(256 - len(output))
            if not chunk:
                return b""
            output.extend(chunk)
        return bytes(output)

    if password is not None:
        command = ("AUTH", username, password) if username else ("AUTH", password)
        connection.sendall(_resp(*command))
        if read_line() != b"+OK\r\n":
            return False
    connection.sendall(_resp("PING"))
    return read_line() == b"+PONG\r\n"


def ensure(root: Path, *, url=DEFAULT_URL, timeout=45):
    if ready(url):
        return
    if url != DEFAULT_URL:
        raise RuntimeError("Configured Redis login store is not reachable; the existing service was not changed.")
    docker = shutil.which("docker.exe") or shutil.which("docker")
    if not docker:
        raise RuntimeError("Redis is required for login sessions. Start a Redis server or Docker Desktop.")
    compose = root / "deploy/docker-compose.yml"
    try:
        subprocess.run([docker, "compose", "-f", str(compose), "up", "-d", "auth-redis"],
                       cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                       check=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Redis login store could not start. Check Docker Desktop and the Redis service configuration.") from exc
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ready(url):
            return
        time.sleep(.5)
    raise RuntimeError("Redis login store did not answer PING after startup; login is unavailable and fails closed.")
