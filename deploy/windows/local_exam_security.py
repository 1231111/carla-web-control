"""Persistent loopback exam-service credentials protected by native Windows ACLs.

This production launcher helper never imports certificate test fixtures.  Tokens
and private keys stay outside the checkout; callers receive file paths only.
An existing incomplete, expired, changed or insecure bundle is never rotated by
startup.  Repair/rotation requires an explicit operator action while services are
stopped.  check() is strictly read-only, including when nothing is configured.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import ssl
import subprocess
import tempfile

try:
    from . import local_identity
except ImportError:
    import local_identity


SCHEMA = "aw-hil.local-exam-security/1"
SERVERS = ("algorithm", "archive", "cloud", "hil")
CLIENTS = ("platform", "simulation", "algorithm", "launcher", "algorithmProbe")
TOKEN_ROLES = ("algorithm", "shadow", "archiveWriter", "archiveRead", "archiveSensor",
               "cloudAdmin", "cloudV1", "cloudV2", "cloudV3", "cloudV4", "hil")
_REPO = Path(__file__).resolve().parents[2]
_TOKEN = re.compile(rb"[A-Za-z0-9_-]{64}\Z")
_MIN_VALID_SECONDS = 86400


class SecurityError(RuntimeError):
    """Safe launcher error: messages never contain key or token material."""


def _directory(state_dir):
    if os.name != "nt":
        raise SecurityError("Local exam service protection requires Windows")
    base = Path(state_dir) if state_dir is not None else Path(os.environ["LOCALAPPDATA"]) / "AI-STAR/runtime"
    directory = Path(os.path.abspath(base)) / "exam-services/security"
    local_identity._not_redirected(directory)
    if directory.resolve().is_relative_to(_REPO):
        raise SecurityError("Exam service credentials must stay outside the source checkout")
    return directory


def _openssl():
    candidates = [shutil.which("openssl"), "C:/Program Files/Git/usr/bin/openssl.exe",
                  "C:/Program Files (x86)/Git/usr/bin/openssl.exe"]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    raise SecurityError("OpenSSL is required to prepare or verify local exam TLS certificates")


def _run(openssl, arguments, label):
    try:
        result = subprocess.run([openssl, *map(str, arguments)], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        raise SecurityError("Local exam TLS operation could not complete: " + label) from None
    if result.returncode:
        raise SecurityError("Local exam TLS verification or generation failed: " + label)
    return result.stdout


def _files():
    return ("ca.pem", "ca.key", *(f"server-{role}.{suffix}" for role in SERVERS for suffix in ("pem", "key")),
            *(f"client-{role}.{suffix}" for role in CLIENTS for suffix in ("pem", "key")),
            *(f"token-{role}.txt" for role in TOKEN_ROLES))


def _paths(directory):
    return {"schemaVersion": SCHEMA, "directory": str(directory), "caFile": str(directory / "ca.pem"),
            "servers": {role: {"certFile": str(directory / f"server-{role}.pem"),
                "keyFile": str(directory / f"server-{role}.key")} for role in SERVERS},
            "clients": {role: {"certFile": str(directory / f"client-{role}.pem"),
                "keyFile": str(directory / f"client-{role}.key")} for role in CLIENTS},
            "tokenFiles": {role: str(directory / f"token-{role}.txt") for role in TOKEN_ROLES}}


def _unique(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("duplicate manifest field")
    return value


def _verify(directory, openssl):
    if not directory.is_dir():
        raise SecurityError("Local exam security is not configured; run normal startup to initialize it")
    try:
        local_identity.verify_acl(directory, directory=True)
        expected = set(_files()) | {"manifest.json"}
        actual = {entry.name for entry in directory.iterdir()}
        if actual != expected:
            # Only report known public filenames; unexpected names may contain
            # operator-supplied sensitive text. Never repair or rotate here.
            missing = ", ".join(sorted(expected - actual)) or "none"
            raise SecurityError("Local exam security bundle is incomplete or contains unexpected files; "
                f"missing files: {missing}; unexpected entry count: {len(actual - expected)}; left unchanged")
        for name in expected:
            path = directory / name
            local_identity.verify_acl(path)
            if not path.is_file() or not 0 < path.stat().st_size <= 65536:
                raise SecurityError("Local exam security bundle has an invalid file; left unchanged")
        manifest = json.loads((directory / "manifest.json").read_bytes(), object_pairs_hook=_unique)
        if (type(manifest) is not dict or set(manifest) != {"schemaVersion", "ownerSid", "createdAt", "sha256"}
                or manifest["schemaVersion"] != SCHEMA or manifest["ownerSid"] != local_identity.current_sid()
                or type(manifest["sha256"]) is not dict or set(manifest["sha256"]) != set(_files())):
            raise SecurityError("Local exam security manifest is invalid; left unchanged")
        datetime.fromisoformat(manifest["createdAt"])
        for name, digest in manifest["sha256"].items():
            if digest != hashlib.sha256((directory / name).read_bytes()).hexdigest():
                raise SecurityError("Local exam security file changed; automatic credential replacement is disabled")
        tokens = [(directory / f"token-{role}.txt").read_bytes() for role in TOKEN_ROLES]
        if any(not _TOKEN.fullmatch(value) for value in tokens) or len(set(tokens)) != len(tokens):
            raise SecurityError("Local exam service credentials are invalid or not independent")
        paths = _paths(directory)
        for name in ("ca.pem", *(f"server-{role}.pem" for role in SERVERS), *(f"client-{role}.pem" for role in CLIENTS)):
            _run(openssl, ["x509", "-in", directory / name, "-checkend", str(_MIN_VALID_SECONDS), "-noout"],
                 "certificate expired or expires within 24 hours; explicit renewal required")
        _run(openssl, ["verify", "-x509_strict", "-CAfile", paths["caFile"], paths["caFile"]], "local CA")
        ca_public = _run(openssl, ["x509", "-in", paths["caFile"], "-pubkey", "-noout"], "CA public key")
        key_public = _run(openssl, ["pkey", "-in", directory / "ca.key", "-pubout"], "CA private key")
        if ca_public != key_public:
            raise SecurityError("Local exam CA certificate and private key differ")
        for role, endpoint in paths["servers"].items():
            for hostname_option, hostname in (("-verify_hostname", "localhost"), ("-verify_ip", "127.0.0.1")):
                _run(openssl, ["verify", "-x509_strict", "-purpose", "sslserver", "-CAfile", paths["caFile"],
                    hostname_option, hostname, endpoint["certFile"]], "server certificate " + role)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(endpoint["certFile"], endpoint["keyFile"])
        for role, endpoint in paths["clients"].items():
            _run(openssl, ["verify", "-x509_strict", "-purpose", "sslclient", "-CAfile", paths["caFile"],
                endpoint["certFile"]], "client certificate " + role)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.load_cert_chain(endpoint["certFile"], endpoint["keyFile"])
        return paths
    except SecurityError:
        raise
    except Exception:
        raise SecurityError("Local exam security validation failed; check Windows ACLs, certificate files and manifest; left unchanged") from None


def check(state_dir=None):
    """Verify and return the existing path configuration without creating files."""
    directory = _directory(state_dir)
    if not directory.exists():
        raise SecurityError("Local exam security is not configured; read-only check created nothing")
    return _verify(directory, _openssl())


def _write(path, value):
    with path.open("xb") as stream:
        stream.write(value); stream.flush(); os.fsync(stream.fileno())
    local_identity.protect_acl(path)


def _generate(directory, openssl):
    ca_cert, ca_key = directory / "ca.pem", directory / "ca.key"
    _run(openssl, ["genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", ca_key], "CA key")
    local_identity.protect_acl(ca_key)
    _run(openssl, ["req", "-new", "-x509", "-sha256", "-key", ca_key, "-out", ca_cert, "-days", "3650",
        "-subj", "/CN=AI-STAR local exam CA", "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign"], "CA certificate")
    local_identity.protect_acl(ca_cert)
    for kind, roles in (("server", SERVERS), ("client", CLIENTS)):
        for role in roles:
            key, cert = directory / f"{kind}-{role}.key", directory / f"{kind}-{role}.pem"
            csr, extension = directory / "pending.csr", directory / "pending.ext"
            _run(openssl, ["genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", key], "endpoint key")
            local_identity.protect_acl(key)
            _run(openssl, ["req", "-new", "-sha256", "-key", key, "-out", csr,
                "-subj", f"/CN=AI-STAR-local-{kind}-{role}"], "endpoint request")
            extensions = ("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
                + "extendedKeyUsage=" + ("serverAuth" if kind == "server" else "clientAuth") + "\n"
                + ("subjectAltName=DNS:localhost,IP:127.0.0.1\n" if kind == "server" else ""))
            _write(extension, extensions.encode("ascii"))
            _run(openssl, ["x509", "-req", "-sha256", "-in", csr, "-CA", ca_cert, "-CAkey", ca_key,
                "-set_serial", "0x" + secrets.token_hex(16), "-days", "365", "-extfile", extension, "-out", cert], "endpoint certificate")
            local_identity.protect_acl(cert)
            csr.unlink(); extension.unlink()
    for role in TOKEN_ROLES:
        _write(directory / f"token-{role}.txt", secrets.token_urlsafe(48).encode("ascii"))
    manifest = {"schemaVersion": SCHEMA, "ownerSid": local_identity.current_sid(),
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "sha256": {name: hashlib.sha256((directory / name).read_bytes()).hexdigest() for name in _files()}}
    _write(directory / "manifest.json", json.dumps(manifest, sort_keys=True, indent=2).encode("utf8"))


def prepare(state_dir=None, *, readonly=False):
    """Create once outside the checkout, otherwise validate and reuse verbatim."""
    if readonly:
        return check(state_dir)
    directory = _directory(state_dir)
    openssl = _openssl()
    if directory.exists():
        return _verify(directory, openssl)
    directory.parent.mkdir(parents=True, exist_ok=True)
    local_identity._not_redirected(directory.parent)
    staging = Path(tempfile.mkdtemp(prefix=".security-pending-", dir=directory.parent))
    try:
        local_identity.protect_acl(staging, directory=True)
        _generate(staging, openssl)
        _verify(staging, openssl)
        try:
            # Windows rename never replaces a destination: concurrent startup
            # reuses the one complete winner instead of rotating credentials.
            os.rename(staging, directory)
        except FileExistsError:
            pass
        return _verify(directory, openssl)
    finally:
        # Only this explicitly created sibling staging directory may be removed.
        if staging.exists() and staging.parent.resolve() == directory.parent.resolve() and staging.name.startswith(".security-pending-"):
            shutil.rmtree(staging)
