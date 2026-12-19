"""Security helpers: Windows DPAPI secret encryption, log secret scrubbing, and OS checks."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import logging
import platform
import re
import sys

DPAPI_PREFIX = "dpapi:"
CRYPTPROTECT_UI_FORBIDDEN = 0x01

# Matches Google API keys (AIza...) to prevent accidental leakage into logs/UI errors
_API_KEY_RE = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wt.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


if sys.platform == "win32":
    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32

    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wt.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptProtectData.restype = wt.BOOL

    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wt.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptUnprotectData.restype = wt.BOOL

    _kernel32.LocalFree.argtypes = [wt.HLOCAL]
    _kernel32.LocalFree.restype = wt.HLOCAL


def protect_secret(plaintext: str) -> str:
    """Encrypt a secret string using Windows DPAPI tied to the current Windows user."""
    if not plaintext:
        return ""
    if plaintext.startswith(DPAPI_PREFIX):
        return plaintext
    if sys.platform != "win32":
        return plaintext

    raw = plaintext.encode("utf-8")
    buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), buf)
    out_blob = _DATA_BLOB()

    ok = _crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "VoxCursorAPIKey",
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok or not out_blob.pbData:
        raise OSError("Не вдалося зашифрувати ключ через Windows DPAPI.")

    try:
        encrypted_bytes = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return DPAPI_PREFIX + base64.b64encode(encrypted_bytes).decode("ascii")
    finally:
        _kernel32.LocalFree(out_blob.pbData)


def unprotect_secret(stored: str) -> str:
    """Decrypt a DPAPI-protected string, or return plaintext as-is for seamless migration."""
    if not stored:
        return ""
    if not stored.startswith(DPAPI_PREFIX):
        return stored
    if sys.platform != "win32":
        return ""

    b64_payload = stored[len(DPAPI_PREFIX) :]
    try:
        enc_bytes = base64.b64decode(b64_payload)
    except Exception:
        return ""
    if not enc_bytes:
        return ""

    buf = ctypes.create_string_buffer(enc_bytes, len(enc_bytes))
    in_blob = _DATA_BLOB(len(enc_bytes), buf)
    out_blob = _DATA_BLOB()

    ok = _crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok or not out_blob.pbData:
        return ""

    try:
        plain_bytes = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return plain_bytes.decode("utf-8")
    finally:
        _kernel32.LocalFree(out_blob.pbData)


def scrub_secrets(text: str) -> str:
    """Mask any Google API keys (AIza...) in error or log messages."""
    if not text:
        return text
    return _API_KEY_RE.sub("AIza***REDACTED***", text)


class SecretRedactingFilter(logging.Filter):
    """Logging filter ensuring API keys never enter disk or console logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = scrub_secrets(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    scrub_secrets(a) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: (scrub_secrets(v) if isinstance(v, str) else v)
                    for k, v in record.args.items()
                }
        return True


def check_system_compatibility() -> tuple[bool, str]:
    """Verify the host environment is 64-bit Windows 10 or newer."""
    if sys.platform != "win32":
        return False, "VoxCursor підтримує лише операційну систему Microsoft Windows 10/11 (64-bit)."

    if sys.maxsize <= 2**32:
        return False, "VoxCursor вимагає 64-бітну версію Windows (x64 / ARM64)."

    try:
        win_ver = sys.getwindowsversion()
        if win_ver.major < 10:
            return (
                False,
                f"Виявлено застарілу версію Windows ({platform.release()}). Потрібна Windows 10 або Windows 11.",
            )
    except Exception:
        pass

    return True, ""
