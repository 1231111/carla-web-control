"""Opt-in Windows protection for existing platform login identities.

No accounts are created. CurrentUser DPAPI seals the credential; only its digest
enters AW_HIL_RUN_IDENTITIES. No command displays or accepts a plaintext token.
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes as w
from datetime import datetime, timezone
import hashlib
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile

SCHEMA = "aw-hil.local-identity/1"
MAGIC = b"AW-HIL-LOCAL-IDENTITY/1\0"
MAX_BYTES = 16384
TOKEN = re.compile(r"[A-Za-z0-9_-]{1,128}")
USER_SCHEMA = "aw-hil.local-users/1"
USER_MAGIC = b"AW-HIL-LOCAL-USERS/1\0"
MAX_USER_BYTES = 65536
MAX_USERS = 64
USER_ID = re.compile(r"[A-Za-z0-9_.@-]{1,128}")


def credential_path():
    return Path(os.environ["LOCALAPPDATA"]) / "AI-STAR/credentials/platform-admin.dpapi"


def users_credential_path():
    return credential_path().with_name("platform-users.dpapi")


def _user_id(user_id):
    if (type(user_id) is not str or not USER_ID.fullmatch(user_id) or user_id.casefold() == "admin"
            or user_id in {".", ".."}):
        raise ValueError("A valid existing non-admin platform user ID is required")
    return user_id


def _platform_user(user_id, role, environment=None):
    """Read the existing platform record only; never create accounts or load an app."""
    _user_id(user_id)
    if type(role) is not str or role not in {"operator", "viewer"}:
        raise ValueError("Supplemental identities support operator or viewer only")
    environment = os.environ if environment is None else environment
    directory = Path(environment.get("AW_HIL_MANAGEMENT_DIR") or
                     Path(__file__).resolve().parents[2] / "modules/platform/services/platform-api/data/management")
    path = directory / "users" / (user_id + ".json")
    try:
        _not_redirected(path)
        if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
            raise ValueError()
        value = json.loads(path.read_bytes(), object_pairs_hook=_unique)
        record = value["record"]
        if (value.get("format") != "aw-hil-management-file" or type(value.get("formatVersion")) is not int
                or value["formatVersion"] != 1 or value.get("kind") != "users" or type(record) is not dict
                or record.get("id") != user_id or record.get("role") != role):
            raise ValueError()
        return record
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        raise RuntimeError("The existing non-admin platform user or permitted role cannot be verified") from None


def _windows():
    if os.name != "nt":
        raise RuntimeError("Local credential protection requires Windows")
    return ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("advapi32", use_last_error=True)


def current_sid():
    kernel, security = _windows()
    kernel.GetCurrentProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    security.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
    security.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD)]
    security.ConvertSidToStringSidW.argtypes = [w.LPVOID, ctypes.POINTER(w.LPWSTR)]
    kernel.LocalFree.argtypes = [w.HLOCAL]
    token, count = w.HANDLE(), w.DWORD()
    if not security.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token)):
        raise RuntimeError("Cannot inspect the current Windows identity")
    try:
        security.GetTokenInformation(token, 1, None, 0, ctypes.byref(count))
        if not 0 < count.value <= 65536:
            raise RuntimeError("Cannot inspect the current Windows identity")
        buffer = ctypes.create_string_buffer(count.value)
        if not security.GetTokenInformation(token, 1, buffer, count, ctypes.byref(count)):
            raise RuntimeError("Cannot inspect the current Windows identity")
        sid = ctypes.c_void_p.from_buffer(buffer).value
        text = w.LPWSTR()
        if not security.ConvertSidToStringSidW(sid, ctypes.byref(text)):
            raise RuntimeError("Cannot inspect the current Windows identity")
        try:
            return text.value
        finally:
            kernel.LocalFree(text)
    finally:
        kernel.CloseHandle(token)


def _sddl(sid, directory):
    flags = "OICI" if directory else ""
    return "D:P" + "".join(f"(A;{flags};FA;;;{principal})" for principal in (sid, "SY", "BA"))


def _canonical_sddl(value):
    kernel, security = _windows()
    descriptor, text = w.LPVOID(), w.LPWSTR()
    security.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [w.LPCWSTR, w.DWORD, ctypes.POINTER(w.LPVOID), w.LPVOID]
    security.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [w.LPVOID, w.DWORD, w.DWORD, ctypes.POINTER(w.LPWSTR), w.LPVOID]
    kernel.LocalFree.argtypes = [w.HLOCAL]
    if not security.ConvertStringSecurityDescriptorToSecurityDescriptorW(value, 1, ctypes.byref(descriptor), None):
        raise RuntimeError("Cannot canonicalize the credential ACL")
    try:
        if not security.ConvertSecurityDescriptorToStringSecurityDescriptorW(descriptor, 1, 4, ctypes.byref(text), None):
            raise RuntimeError("Cannot canonicalize the credential ACL")
        return text.value
    finally:
        if text:
            kernel.LocalFree(text)
        kernel.LocalFree(descriptor)


def _not_redirected(path):
    kernel, _ = _windows()
    kernel.GetFileAttributesW.argtypes = [w.LPCWSTR]
    kernel.GetFileAttributesW.restype = w.DWORD
    # Check every existing component. Credentials cannot cross a junction/symlink.
    for candidate in (path, *path.parents):
        attributes = kernel.GetFileAttributesW(str(candidate))
        if attributes != 0xFFFFFFFF and attributes & 0x400:
            raise RuntimeError("Credential paths cannot contain reparse points")


def protect_acl(path, *, directory=False):
    kernel, security = _windows()
    _not_redirected(path)
    descriptor = w.LPVOID()
    security.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [w.LPCWSTR, w.DWORD, ctypes.POINTER(w.LPVOID), w.LPVOID]
    security.GetSecurityDescriptorDacl.argtypes = [w.LPVOID, ctypes.POINTER(w.BOOL), ctypes.POINTER(w.LPVOID), ctypes.POINTER(w.BOOL)]
    security.SetNamedSecurityInfoW.argtypes = [w.LPWSTR, ctypes.c_int, w.DWORD, w.LPVOID, w.LPVOID, w.LPVOID, w.LPVOID]
    kernel.LocalFree.argtypes = [w.HLOCAL]
    if not security.ConvertStringSecurityDescriptorToSecurityDescriptorW(_sddl(current_sid(), directory), 1, ctypes.byref(descriptor), None):
        raise RuntimeError("Cannot prepare a protected credential ACL")
    try:
        present, defaulted, dacl = w.BOOL(), w.BOOL(), w.LPVOID()
        if not security.GetSecurityDescriptorDacl(descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)):
            raise RuntimeError("Cannot prepare a protected credential ACL")
        if security.SetNamedSecurityInfoW(str(path), 1, 4 | 0x80000000, None, None, dacl, None):
            raise RuntimeError("Cannot restrict the credential ACL")
    finally:
        kernel.LocalFree(descriptor)
    verify_acl(path, directory=directory)


def verify_acl(path, *, directory=False):
    kernel, security = _windows()
    _not_redirected(path)
    security.GetNamedSecurityInfoW.argtypes = [w.LPCWSTR, ctypes.c_int, w.DWORD,
        ctypes.POINTER(w.LPVOID), ctypes.POINTER(w.LPVOID), ctypes.POINTER(w.LPVOID), ctypes.POINTER(w.LPVOID), ctypes.POINTER(w.LPVOID)]
    security.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [w.LPVOID, w.DWORD, w.DWORD, ctypes.POINTER(w.LPWSTR), w.LPVOID]
    kernel.LocalFree.argtypes = [w.HLOCAL]
    descriptor, text = w.LPVOID(), w.LPWSTR()
    if security.GetNamedSecurityInfoW(str(path), 1, 4, None, None, None, None, ctypes.byref(descriptor)):
        raise RuntimeError("Cannot verify the credential ACL")
    try:
        if not security.ConvertSecurityDescriptorToStringSecurityDescriptorW(descriptor, 1, 4, ctypes.byref(text), None):
            raise RuntimeError("Cannot verify the credential ACL")
        actual = text.value
        expected = _canonical_sddl(_sddl(current_sid(), directory))
        # Windows may reorder explicit ACEs. No inherited, additional or weaker ACE is accepted.
        if not actual.startswith("D:P") or set(re.findall(r"\([^)]*\)", actual)) != set(re.findall(r"\([^)]*\)", expected)) or actual.count("(") != 3:
            raise RuntimeError("Credential ACL is not restricted to the current user, SYSTEM and Administrators")
    finally:
        if text:
            kernel.LocalFree(text)
        kernel.LocalFree(descriptor)


class _Blob(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def _blob(data):
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    return _Blob(len(data), buffer), buffer


def _dpapi(data, *, decrypt=False):
    kernel, _ = _windows()
    crypto = ctypes.WinDLL("crypt32", use_last_error=True)
    original, backing = _blob(data)
    entropy, entropy_backing = _blob(SCHEMA.encode("ascii"))
    output = _Blob()
    kernel.LocalFree.argtypes = [w.HLOCAL]
    if decrypt:
        crypto.CryptUnprotectData.argtypes = [ctypes.POINTER(_Blob), w.LPVOID, ctypes.POINTER(_Blob), w.LPVOID, w.LPVOID, w.DWORD, ctypes.POINTER(_Blob)]
        success = crypto.CryptUnprotectData(ctypes.byref(original), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(output))
    else:
        crypto.CryptProtectData.argtypes = [ctypes.POINTER(_Blob), w.LPCWSTR, ctypes.POINTER(_Blob), w.LPVOID, w.LPVOID, w.DWORD, ctypes.POINTER(_Blob)]
        success = crypto.CryptProtectData(ctypes.byref(original), "AW-HIL existing admin credential", ctypes.byref(entropy), None, None, 1, ctypes.byref(output))
    if not success:
        raise RuntimeError("Windows could not unseal the current-user credential" if decrypt else "Windows could not protect the current-user credential")
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.memset(output.data, 0, output.size)
        kernel.LocalFree(output.data)
        ctypes.memset(backing, 0, len(data))


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError()
    return result


def _read(path):
    verify_acl(path.parent, directory=True)
    verify_acl(path)
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise RuntimeError("The protected credential file is invalid")
    raw = path.read_bytes()
    if not raw.startswith(MAGIC):
        raise RuntimeError("The protected credential format is invalid")
    try:
        document = json.loads(_dpapi(raw[len(MAGIC):], decrypt=True), object_pairs_hook=_unique)
        if (not isinstance(document, dict) or set(document) != {"schemaVersion", "userId", "role", "credential", "createdAt"}
                or document["schemaVersion"] != SCHEMA or document["userId"] != "admin" or document["role"] != "operator"
                or not isinstance(document["credential"], str) or not TOKEN.fullmatch(document["credential"])
                or not isinstance(document["createdAt"], str)):
            raise ValueError()
        datetime.fromisoformat(document["createdAt"])
        return document
    except Exception:
        raise RuntimeError("The protected credential cannot be validated for this Windows user") from None


def _read_users(path, *, environment=None):
    verify_acl(path.parent, directory=True)
    verify_acl(path)
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_USER_BYTES:
        raise RuntimeError("The supplemental identity file is invalid")
    raw = path.read_bytes()
    if not raw.startswith(USER_MAGIC):
        raise RuntimeError("The supplemental identity format is invalid")
    try:
        document = json.loads(_dpapi(raw[len(USER_MAGIC):], decrypt=True), object_pairs_hook=_unique)
        if (type(document) is not dict or set(document) != {"schemaVersion", "users"}
                or document["schemaVersion"] != USER_SCHEMA or type(document["users"]) is not dict
                or not 1 <= len(document["users"]) <= MAX_USERS):
            raise ValueError()
        digests = set()
        for user_id, row in document["users"].items():
            _user_id(user_id)
            if (type(row) is not dict or set(row) != {"role", "credential", "createdAt"}
                    or type(row["role"]) is not str or row["role"] not in {"operator", "viewer"}
                    or type(row["credential"]) is not str or not TOKEN.fullmatch(row["credential"])
                    or type(row["createdAt"]) is not str):
                raise ValueError()
            datetime.fromisoformat(row["createdAt"])
            digest = hashlib.sha256(row["credential"].encode("ascii")).hexdigest()
            if digest in digests:
                raise ValueError()
            digests.add(digest)
            _platform_user(user_id, row["role"], environment)
        return document
    except Exception:
        raise RuntimeError("Supplemental identities cannot be validated for this Windows user and platform records") from None


def provision_user(user_id, role="operator", credential=None, path=None):
    """Append a protected credential for one existing user; never replace an identity."""
    _platform_user(user_id, role)
    if credential is not None and (type(credential) is not str or not TOKEN.fullmatch(credential)):
        raise ValueError("Credential must contain 1-128 ASCII letters, digits, underscores or hyphens")
    path = Path(path) if path is not None else users_credential_path()
    if path.name.casefold() == "platform-admin.dpapi" or path == credential_path():
        raise ValueError("Supplemental identities cannot replace the admin credential file")
    _not_redirected(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        verify_acl(path.parent, directory=True)
    else:
        protect_acl(path.parent, directory=True)
    lock = path.with_name(path.name + ".lock")
    _not_redirected(lock)
    try:
        descriptor = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise RuntimeError("Supplemental identity update is locked; files were left unchanged") from None
    temporary = None
    try:
        os.close(descriptor)
        protect_acl(lock)
        original = path.read_bytes() if path.exists() else None
        document = _read_users(path) if original is not None else {"schemaVersion": USER_SCHEMA, "users": {}}
        if user_id in document["users"]:
            raise RuntimeError("A credential for this platform user already exists; it was left unchanged")
        if len(document["users"]) >= MAX_USERS:
            raise RuntimeError("The supplemental identity limit was reached")
        secret = secrets.token_urlsafe(32) if credential is None else credential
        digest = hashlib.sha256(secret.encode("ascii")).hexdigest()
        used = {hashlib.sha256(row["credential"].encode("ascii")).hexdigest() for row in document["users"].values()}
        admin = path.with_name("platform-admin.dpapi")
        if admin.exists():
            used.add(hashlib.sha256(_read(admin)["credential"].encode("ascii")).hexdigest())
        if digest in used:
            raise ValueError("The credential is already assigned to another protected identity")
        document["users"][user_id] = {"role": role, "credential": secret,
            "createdAt": datetime.now(timezone.utc).isoformat()}
        sealed = USER_MAGIC + _dpapi(json.dumps(document, separators=(",", ":")).encode())
        if len(sealed) > MAX_USER_BYTES:
            raise RuntimeError("The supplemental identity file exceeds its bound")
        descriptor, name = tempfile.mkstemp(prefix=".users-", suffix=".dpapi", dir=path.parent)
        temporary = Path(name)
        with os.fdopen(descriptor, "wb") as output:
            output.write(sealed); output.flush(); os.fsync(output.fileno())
        protect_acl(temporary)
        _read_users(temporary)
        _not_redirected(path)
        if original is None:
            os.rename(temporary, path)
        else:
            if not path.is_file() or path.read_bytes() != original:
                raise RuntimeError("The supplemental identity file changed; no replacement was performed")
            os.replace(temporary, path)
        verify_acl(path)
        _read_users(path)
        return path
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
        lock.unlink()


def read_user(user_id, path=None):
    """Return an existing supplemental secret in memory only; no display or copy."""
    _user_id(user_id)
    path = Path(path) if path is not None else users_credential_path()
    document = _read_users(path)
    try:
        return document["users"][user_id]["credential"]
    except KeyError:
        raise RuntimeError("No protected credential exists for this platform user") from None


def provision(path=None):
    """Create once. Never reset an existing or damaged credential implicitly."""
    path = Path(path) if path is not None else credential_path()
    if path.exists():
        raise RuntimeError("A local credential file already exists; it was left unchanged")
    _not_redirected(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    protect_acl(path.parent, directory=True)
    document = {"schemaVersion": SCHEMA, "userId": "admin", "role": "operator",
        "credential": secrets.token_urlsafe(32), "createdAt": datetime.now(timezone.utc).isoformat()}
    sealed = MAGIC + _dpapi(json.dumps(document, separators=(",", ":")).encode())
    descriptor, temporary = tempfile.mkstemp(prefix=".identity-", suffix=".dpapi", dir=path.parent)
    temporary = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(sealed); output.flush(); os.fsync(output.fileno())
        protect_acl(temporary)
        os.rename(temporary, path)  # Windows never replaces an existing destination.
        verify_acl(path)
        _read(path)
        return path
    finally:
        if temporary.exists():
            temporary.unlink()


def set_password(password, path=None):
    """Explicitly rotate an existing identity; keep DPAPI and ACL protection."""
    if not isinstance(password, str) or not TOKEN.fullmatch(password):
        raise ValueError("Password must contain 1-128 ASCII letters, digits, underscores or hyphens")
    path = Path(path) if path is not None else credential_path()
    document = _read(path)
    document["credential"] = password
    sealed = MAGIC + _dpapi(json.dumps(document, separators=(",", ":")).encode())
    descriptor, temporary = tempfile.mkstemp(prefix=".identity-", suffix=".dpapi", dir=path.parent)
    temporary = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(sealed); output.flush(); os.fsync(output.fileno())
        protect_acl(temporary)
        os.replace(temporary, path)
        verify_acl(path)
        _read(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def policy_overrides(environment=None, path=None, user_path=None):
    """An explicit existing policy wins; no file means no new policy or fallback."""
    environment = os.environ if environment is None else environment
    if "AW_HIL_RUN_IDENTITIES" in environment:
        return {}
    path = Path(path) if path is not None else credential_path()
    user_path = Path(user_path) if user_path is not None else path.with_name("platform-users.dpapi")
    _not_redirected(user_path)
    policy = {}
    if path.exists():
        document = _read(path)
        policy["admin"] = {"sha256": hashlib.sha256(document["credential"].encode("ascii")).hexdigest(), "role": "operator"}
    if user_path.exists():
        users = _read_users(user_path, environment=environment)
        for user_id, document in users["users"].items():
            policy[user_id] = {"sha256": hashlib.sha256(document["credential"].encode("ascii")).hexdigest(), "role": document["role"]}
    if not policy:
        return {}
    if len({row["sha256"] for row in policy.values()}) != len(policy):
        raise RuntimeError("Protected identities have conflicting credentials")
    return {"AW_HIL_RUN_IDENTITIES": json.dumps(policy, separators=(",", ":"))}


def copy_credential(path=None):
    """Explicit user action only. No clipboard access during provision/startup."""
    path = Path(path) if path is not None else credential_path()
    document = _read(path)
    kernel, _ = _windows()
    clipboard = ctypes.WinDLL("user32", use_last_error=True)
    clipboard.OpenClipboard.argtypes = [w.HWND]
    clipboard.SetClipboardData.argtypes = [w.UINT, w.HANDLE]
    clipboard.SetClipboardData.restype = w.HANDLE
    kernel.GlobalAlloc.argtypes = [w.UINT, ctypes.c_size_t]; kernel.GlobalAlloc.restype = w.HGLOBAL
    kernel.GlobalLock.argtypes = [w.HGLOBAL]; kernel.GlobalLock.restype = w.LPVOID
    kernel.GlobalUnlock.argtypes = [w.HGLOBAL]; kernel.GlobalFree.argtypes = [w.HGLOBAL]
    raw = (document["credential"] + "\0").encode("utf-16le")
    memory = kernel.GlobalAlloc(2, len(raw))
    if not memory:
        raise RuntimeError("Cannot prepare the credential clipboard")
    try:
        pointer = kernel.GlobalLock(memory)
        if not pointer:
            raise RuntimeError("Cannot prepare the credential clipboard")
        ctypes.memmove(pointer, raw, len(raw)); kernel.GlobalUnlock(memory)
        if not clipboard.OpenClipboard(None):
            raise RuntimeError("Clipboard is busy; its contents were left unchanged")
        try:
            if not clipboard.EmptyClipboard() or not clipboard.SetClipboardData(13, memory):
                raise RuntimeError("Cannot copy the credential to the Windows clipboard")
            memory = None  # Windows owns the successfully published allocation.
        finally:
            clipboard.CloseClipboard()
    finally:
        if memory:
            kernel.GlobalFree(memory)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Current-user Windows protection for the existing AW-HIL admin credential")
    parser.add_argument("command", choices=("init", "status", "copy", "set-password"))
    args = parser.parse_args(argv)
    try:
        path = credential_path()
        if args.command == "init":
            provision(path)
            print("Existing admin credential provisioned with current-user DPAPI and restricted ACL.")
            print(str(path))
        elif args.command == "set-password":
            password = getpass.getpass("New password: ")
            confirmation = getpass.getpass("Confirm password: ")
            if password != confirmation:
                raise ValueError("Password confirmation does not match")
            set_password(password, path)
            password = confirmation = ""
            print("Existing admin password updated. Reload the idle management and editor services to apply it.")
        elif args.command == "copy":
            copy_credential(path)
            print("Existing admin credential copied by explicit request. Paste it into the local editor login.")
        else:
            if path.exists():
                _read(path)
                print("Protected existing admin credential: present and verified.")
            else:
                print("Protected existing admin credential: not configured.")
        return 0
    except Exception:
        # Never print exception data: lower layers may be supplied by local Windows APIs.
        print("Local credential operation failed; no credential was displayed. Check the file, Windows user and ACL.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
