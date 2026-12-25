"""Loopback-only integration helpers. The caller owns a TemporaryDirectory."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import shutil
import ssl
import subprocess
import sys
import sysconfig
from tempfile import mkdtemp
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cluster_runtime.transport import Endpoint


_SOURCE_PROJECTS = {
    "ingest": "modules/data_storage/services/ingestion-service",
    "archive": "modules/data_storage/services/archive-service",
    "replay": "modules/data_storage/services/replay-service",
    "replicate": "modules/data_storage/services/replication-service",
    "algorithm-runtime": "modules/algorithm_center/services/algorithm-service",
}


def service_entry(service: str) -> Path:
    """Run a source project or exclusively its extracted, self-contained release."""
    project = _SOURCE_PROJECTS[service]
    release = os.environ.get("AW_TEST_RELEASE_ROOT")
    if release is None:
        return (ROOT / project / "main.py").resolve(strict=True)
    if not release.strip():
        raise ValueError("AW_TEST_RELEASE_ROOT must name an extracted release directory")
    directory = Path(release).resolve(strict=True) / service
    script = directory / "main.py"
    # A missing runtime would activate the entry point's source-checkout imports.
    for path in (script, directory / "cluster_runtime/transport.py"):
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError(f"Invalid extracted service file: {path}")
    return script


class TestTLS:
    """Issue a one-day CA and separate server/client identities in a private test tree."""

    __test__ = False

    def __init__(self, root):
        self.path = Path(mkdtemp(prefix="test-tls-", dir=root)).resolve()
        openssl = shutil.which("openssl")
        if not openssl and os.name == "nt":
            git = shutil.which("git")
            if git:
                openssl = shutil.which(str(Path(git).resolve().parents[1] / "usr/bin/openssl.exe"))
        if not openssl:
            raise RuntimeError("The isolated TLS integration test requires OpenSSL")

        def run(*args):
            subprocess.run([openssl, *args], cwd=self.path, check=True, timeout=15,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        for role in ("ca", "server", "client"):
            config = f"{role}.cnf"
            (self.path / config).write_text(
                f"[req]\nprompt=no\ndistinguished_name=dn\n[dn]\nCN=isolated-{role}\n", encoding="ascii")
            request = ["req", "-config", config, "-new", "-nodes", "-newkey", "ec",
                       "-pkeyopt", "ec_paramgen_curve:prime256v1", "-keyout", f"{role}.key", "-sha256"]
            if role == "ca":
                run(*request, "-x509", "-days", "1", "-out", "ca.crt",
                    "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
                    "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                    "-addext", "subjectKeyIdentifier=hash")
                continue
            run(*request, "-out", f"{role}.csr")
            extensions = ("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
                          "authorityKeyIdentifier=keyid\nsubjectKeyIdentifier=hash\n"
                          f"extendedKeyUsage={role}Auth\n")
            if role == "server":
                extensions += "subjectAltName=IP:127.0.0.1\n"
            (self.path / f"{role}.ext").write_text(extensions, encoding="ascii")
            run("x509", "-req", "-in", f"{role}.csr", "-CA", "ca.crt", "-CAkey", "ca.key",
                "-CAcreateserial", "-days", "1", "-sha256", "-extfile", f"{role}.ext", "-out", f"{role}.crt")

    def token_file(self, name):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
            raise ValueError("Invalid fixture token name")
        path = self.path / (name + ".token")
        with path.open("x", encoding="ascii") as output:
            output.write(secrets.token_urlsafe(32))
        return str(path)

    def client_env(self, prefix, url, token_file):
        return {prefix + "_URL": url, prefix + "_TOKEN_FILE": str(token_file),
                prefix + "_CA_FILE": str(self.path / "ca.crt"),
                prefix + "_CERT_FILE": str(self.path / "client.crt"),
                prefix + "_KEY_FILE": str(self.path / "client.key")}

    def endpoint(self, url, token_file):
        context = ssl.create_default_context(cafile=str(self.path / "ca.crt"))
        context.load_cert_chain(self.path / "client.crt", self.path / "client.key")
        return Endpoint(url, context, Path(token_file).read_text(encoding="ascii").strip())

    @contextmanager
    def service(self, script, service, env, token_file):
        """Start exactly one entry point and verify its own ephemeral TLS listener."""
        script = (ROOT / script).resolve(strict=True)
        settings = {k: v for k, v in os.environ.items()
                    if not k.upper().startswith(("AW_HIL_", "PYTHON", "SSLKEYLOGFILE"))}
        settings.update({key: str(value) for key, value in env.items()})
        settings.update(AW_HIL_BIND_HOST="127.0.0.1", AW_HIL_BIND_PORT="0",
                        AW_HIL_TLS_CA_FILE=str(self.path / "ca.crt"),
                        AW_HIL_TLS_CERT_FILE=str(self.path / "server.crt"),
                        AW_HIL_TLS_KEY_FILE=str(self.path / "server.key"),
                        PYTHONUTF8="1", PYTHONNOUSERSITE="1")
        executable = sys.executable
        if os.name == "nt" and sys.prefix != sys.base_prefix:
            # The Windows venv launcher spawns a grandchild which survives
            # terminate(). Own the actual interpreter and use this venv's libraries.
            executable = sys._base_executable
            settings["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(
                sysconfig.get_path(name) for name in ("purelib", "platlib")))
        log = self.path / (secrets.token_hex(8) + ".log")
        with log.open("xb") as output:
            process = subprocess.Popen([executable, "-B", "-u", str(script)], cwd=script.parent,
                                       stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                                       env=settings, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                deadline = time.monotonic() + 20
                while True:
                    data = log.read_text(encoding="utf-8", errors="replace")
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError(f"{service} did not start: {data[-1800:]}")
                    match = re.search(r"Uvicorn running on (https://127\.0\.0\.1:[0-9]+)", data)
                    if match:
                        break
                    time.sleep(.025)
                url = match.group(1)
                probe = self.endpoint(url, token_file)
                try:
                    probe.verify(service, timeout=5)
                finally:
                    probe.close()
                yield url
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
