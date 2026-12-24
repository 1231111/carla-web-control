"""Opt-in Windows protection for the platform's existing admin credential.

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


def credential_path():
    return Path(os.environ["LOCALAPPDATA"]) / "AI-STAR/credentials/platform-admin.dpapi"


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


def policy_overrides(environment=None, path=None):
    """An explicit existing policy wins; no file means no new policy or fallback."""
    environment = os.environ if environment is None else environment
    if "AW_HIL_RUN_IDENTITIES" in environment:
        return {}
    path = Path(path) if path is not None else credential_path()
    if not path.exists():
        return {}
    document = _read(path)
    policy = {"admin": {"sha256": hashlib.sha256(document["credential"].encode("ascii")).hexdigest(), "role": "operator"}}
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
