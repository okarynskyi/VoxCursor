"""Reliable Unicode text injection at the active Windows cursor via Clipboard + SendInput."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import sys
import threading
import time
from typing import Optional

log = logging.getLogger(__name__)

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002

VK_CONTROL = 0x11
VK_V = 0x56

MODIFIER_VKS_TO_WAIT = (
    0xA0, 0xA1,  # LShift, RShift
    0xA2, 0xA3,  # LCtrl, RCtrl
    0xA4, 0xA5,  # LAlt, RAlt
    0x5B, 0x5C,  # LWin, RWin
)


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wt.LONG),
        ("dy", wt.LONG),
        ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wt.DWORD),
        ("wParamL", wt.WORD),
        ("wParamH", wt.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("_union",)
    _fields_ = [
        ("type", wt.DWORD),
        ("_union", _INPUT_UNION),
    ]


if sys.platform == "win32":
    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32

    _user32.OpenClipboard.argtypes = [wt.HWND]
    _user32.OpenClipboard.restype = wt.BOOL
    _user32.CloseClipboard.argtypes = []
    _user32.CloseClipboard.restype = wt.BOOL
    _user32.EmptyClipboard.argtypes = []
    _user32.EmptyClipboard.restype = wt.BOOL
    _user32.IsClipboardFormatAvailable.argtypes = [wt.UINT]
    _user32.IsClipboardFormatAvailable.restype = wt.BOOL
    _user32.GetClipboardData.argtypes = [wt.UINT]
    _user32.GetClipboardData.restype = wt.HANDLE
    _user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
    _user32.SetClipboardData.restype = wt.HANDLE
    _user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    _user32.SendInput.restype = wt.UINT
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short

    _kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = wt.HGLOBAL
    _kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
    _kernel32.GlobalLock.restype = ctypes.c_void_p
    _kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
    _kernel32.GlobalUnlock.restype = wt.BOOL
    _kernel32.GlobalFree.argtypes = [wt.HGLOBAL]
    _kernel32.GlobalFree.restype = wt.HGLOBAL


def _open_clipboard_with_retry(attempts: int = 8, delay_s: float = 0.015) -> bool:
    for _ in range(attempts):
        if _user32.OpenClipboard(None):
            return True
        time.sleep(delay_s)
    return False


def get_clipboard_text() -> Optional[str]:
    """Read CF_UNICODETEXT from Windows clipboard, or None if unavailable."""
    if sys.platform != "win32":
        return None
    if not _user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None
    if not _open_clipboard_with_retry():
        return None
    try:
        handle = _user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = _kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            _kernel32.GlobalUnlock(handle)
    finally:
        _user32.CloseClipboard()


def set_clipboard_text(text: str) -> bool:
    """Write UTF-16LE Unicode text to Windows clipboard."""
    if sys.platform != "win32":
        return False
    encoded = text.encode("utf-16-le") + b"\x00\x00"
    if not _open_clipboard_with_retry():
        return False
    try:
        if not _user32.EmptyClipboard():
            return False
        h_mem = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not h_mem:
            return False
        ptr = _kernel32.GlobalLock(h_mem)
        if not ptr:
            _kernel32.GlobalFree(h_mem)
            return False
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            _kernel32.GlobalUnlock(h_mem)
        if not _user32.SetClipboardData(CF_UNICODETEXT, h_mem):
            _kernel32.GlobalFree(h_mem)
            return False
        return True
    finally:
        _user32.CloseClipboard()


def _wait_modifiers_released(timeout_s: float = 0.35) -> None:
    """Wait briefly until physical modifier keys are released before sending Ctrl+V."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        any_held = any(_user32.GetAsyncKeyState(vk) & 0x8000 for vk in MODIFIER_VKS_TO_WAIT)
        if not any_held:
            return
        time.sleep(0.015)


def _send_ctrl_v() -> None:
    events = (INPUT * 4)()
    events[0].type = INPUT_KEYBOARD
    events[0].ki = KEYBDINPUT(wVk=VK_CONTROL, wScan=0, dwFlags=0, time=0, dwExtraInfo=0)

    events[1].type = INPUT_KEYBOARD
    events[1].ki = KEYBDINPUT(wVk=VK_V, wScan=0, dwFlags=0, time=0, dwExtraInfo=0)

    events[2].type = INPUT_KEYBOARD
    events[2].ki = KEYBDINPUT(wVk=VK_V, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)

    events[3].type = INPUT_KEYBOARD
    events[3].ki = KEYBDINPUT(wVk=VK_CONTROL, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)

    sent = _user32.SendInput(4, events, ctypes.sizeof(INPUT))
    if sent != 4:
        log.warning("SendInput sent %d/4 events", sent)


def paste_text_at_cursor(
    text: str,
    restore_clipboard: bool = True,
    append_trailing_space: bool = False,
) -> bool:
    """Paste Unicode text into whichever window currently has cursor focus."""
    if not text:
        return False
    payload = f"{text} " if append_trailing_space and not text.endswith(" ") else text

    if sys.platform != "win32":
        log.info("[non-win32 mock paste] %s", payload)
        return True

    _wait_modifiers_released(timeout_s=0.35)

    previous_text = get_clipboard_text() if restore_clipboard else None
    if not set_clipboard_text(payload):
        log.error("Failed to write transcript to clipboard")
        return False

    time.sleep(0.025)
    _send_ctrl_v()

    if restore_clipboard and previous_text is not None:
        def _restore() -> None:
            time.sleep(0.25)
            # Only restore if the user didn't copy something new in the meantime
            if get_clipboard_text() == payload:
                set_clipboard_text(previous_text)

        threading.Thread(target=_restore, daemon=True).start()

    return True
