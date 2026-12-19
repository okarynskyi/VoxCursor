"""Layout-independent Windows global hotkey listener via Win32 WH_KEYBOARD_LL."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import sys
import threading
from dataclasses import dataclass
from typing import Callable, Optional

log = logging.getLogger(__name__)

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
LLKHF_INJECTED = 0x00000010

VK_ESCAPE = 0x1B
VK_MENU_MASK = 0xE8  # Unassigned VK used (as in AutoHotkey) to suppress solo Alt/Win menu activation
ALT_OR_WIN_VKS: frozenset[int] = frozenset({0xA4, 0xA5, 0x12, 0x5B, 0x5C})

# Virtual key mappings (100% independent of active Ukrainian/English keyboard layout)
MODIFIER_GROUPS: dict[str, frozenset[int]] = {
    "ctrl": frozenset({0xA2, 0xA3, 0x11}),
    "shift": frozenset({0xA0, 0xA1, 0x10}),
    "alt": frozenset({0xA4, 0xA5, 0x12}),
    "win": frozenset({0x5B, 0x5C}),
    "lctrl": frozenset({0xA2}),
    "rctrl": frozenset({0xA3}),
    "lshift": frozenset({0xA0}),
    "rshift": frozenset({0xA1}),
    "lalt": frozenset({0xA4}),
    "ralt": frozenset({0xA5}),
    "lwin": frozenset({0x5B}),
    "rwin": frozenset({0x5C}),
}

ALL_MODIFIER_VKS: frozenset[int] = frozenset().union(*MODIFIER_GROUPS.values())

NAMED_KEYS: dict[str, int] = {
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "backspace": 0x08,
    "capslock": 0x14,
    "pause": 0x13,
    "insert": 0x2D,
    "delete": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "backquote": 0xC0,
    "`": 0xC0,
    "~": 0xC0,
    "-": 0xBD,
    "=": 0xBB,
    "[": 0xDB,
    "]": 0xDD,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    "\\": 0xDC,
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
    **{chr(c).lower(): c for c in range(0x41, 0x5B)},  # A-Z
    **{str(d): 0x30 + d for d in range(0, 10)},  # 0-9
}

CANONICAL_DISPLAY: dict[str, str] = {
    "ctrl": "Ctrl",
    "shift": "Shift",
    "alt": "Alt",
    "win": "Win",
    "lctrl": "LCtrl",
    "rctrl": "RCtrl",
    "lshift": "LShift",
    "rshift": "RShift",
    "lalt": "LAlt",
    "ralt": "RAlt",
    "lwin": "LWin",
    "rwin": "RWin",
    "space": "Space",
    "tab": "Tab",
    "enter": "Enter",
    "backspace": "Backspace",
    "capslock": "CapsLock",
    "pause": "Pause",
    "insert": "Insert",
    "delete": "Delete",
    "home": "Home",
    "end": "End",
    "pageup": "PageUp",
    "pagedown": "PageDown",
    "backquote": "`",
}


def vk_to_name(vk: int) -> Optional[str]:
    """Convert a Win32 VK code to a clean display token."""
    for token, vks in MODIFIER_GROUPS.items():
        if token in ("lctrl", "rctrl", "lshift", "rshift", "lalt", "ralt", "lwin", "rwin") and vk in vks:
            return CANONICAL_DISPLAY[token]
    if 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x30 <= vk <= 0x39:
        return chr(vk)
    if 0x70 <= vk <= 0x87:
        return f"F{vk - 0x6F}"
    for name, code in NAMED_KEYS.items():
        if code == vk:
            return CANONICAL_DISPLAY.get(name, name.upper())
    return None


@dataclass(frozen=True)
class HotkeySpec:
    """Parsed hotkey specification matching a set of required VK groups."""

    display: str
    required_groups: tuple[frozenset[int], ...]
    allowed_modifier_vks: frozenset[int]
    trigger_vks: frozenset[int]  # Non-modifier keys (if any)

    @classmethod
    def parse(cls, hotkey_str: str) -> "HotkeySpec":
        parts = [p.strip() for p in hotkey_str.split("+") if p.strip()]
        if not parts:
            raise ValueError("Комбінація клавіш не може бути порожньою.")

        groups: list[frozenset[int]] = []
        allowed_mods: set[int] = set()
        triggers: set[int] = set()
        display_tokens: list[str] = []

        for raw in parts:
            key = raw.lower().replace(" ", "")
            if key in MODIFIER_GROUPS:
                vks = MODIFIER_GROUPS[key]
                groups.append(vks)
                allowed_mods.update(vks)
                display_tokens.append(CANONICAL_DISPLAY.get(key, raw))
            elif key in NAMED_KEYS:
                vk = NAMED_KEYS[key]
                groups.append(frozenset({vk}))
                triggers.add(vk)
                display_tokens.append(CANONICAL_DISPLAY.get(key, key.upper()))
            else:
                raise ValueError(f"Невідома клавіша в комбінації: {raw}")

        return cls(
            display="+".join(display_tokens),
            required_groups=tuple(groups),
            allowed_modifier_vks=frozenset(allowed_mods),
            trigger_vks=frozenset(triggers),
        )

    def matches(self, pressed_vks: set[int]) -> bool:
        """True when all required key groups are held and no extra modifiers are held."""
        for group in self.required_groups:
            if not (pressed_vks & group):
                return False
        # Reject if user is holding an unrelated modifier (e.g. Shift when hotkey is Ctrl+Space)
        held_modifiers = pressed_vks & ALL_MODIFIER_VKS
        extra_modifiers = held_modifiers - self.allowed_modifier_vks
        if extra_modifiers:
            return False
        return True


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class GlobalHotkeyManager:
    """Listens globally for a configured hotkey using a low-level Windows keyboard hook."""

    def __init__(
        self,
        hotkey: str,
        on_press: Callable[[], None],
        on_release: Callable[[], None],
        on_cancel: Callable[[], None],
        is_recording_fn: Callable[[], bool],
    ) -> None:
        self._spec = HotkeySpec.parse(hotkey)
        self._on_press = on_press
        self._on_release = on_release
        self._on_cancel = on_cancel
        self._is_recording_fn = is_recording_fn

        self._lock = threading.Lock()
        self._paused = False
        self._pressed_vks: set[int] = set()
        self._suppressed_vks: set[int] = set()
        self._combo_active = False

        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._hook_handle = None
        self._hook_proc = None
        self._ready = threading.Event()

    def set_hotkey(self, hotkey: str) -> HotkeySpec:
        spec = HotkeySpec.parse(hotkey)
        with self._lock:
            self._spec = spec
            self._combo_active = False
            self._pressed_vks.clear()
            self._suppressed_vks.clear()
        return spec

    def set_paused(self, paused: bool) -> None:
        """Pause triggering (e.g. while user is recording a new hotkey in Settings)."""
        with self._lock:
            self._paused = paused
            self._combo_active = False
            self._pressed_vks.clear()
            self._suppressed_vks.clear()

    def start(self) -> None:
        if sys.platform != "win32":
            log.warning("GlobalHotkeyManager only runs on Windows")
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._ready.clear()
        self._thread = threading.Thread(target=self._hook_loop, name="WinHotkeyHook", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def stop(self) -> None:
        tid = self._thread_id
        if tid is not None and sys.platform == "win32":
            ctypes.windll.user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
            self._thread_id = None

    def _hook_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        LRESULT = ctypes.c_ssize_t
        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)

        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
        user32.SetWindowsHookExW.restype = wt.HHOOK
        user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
        user32.CallNextHookEx.restype = LRESULT
        user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
        user32.UnhookWindowsHookEx.restype = wt.BOOL
        user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
        user32.GetMessageW.restype = wt.BOOL
        user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
        user32.PostThreadMessageW.restype = wt.BOOL
        kernel32.GetCurrentThreadId.restype = wt.DWORD

        self._thread_id = kernel32.GetCurrentThreadId()

        def low_level_proc(n_code: int, w_param: int, l_param: int) -> int:
            if n_code == 0:
                kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not (kb.flags & LLKHF_INJECTED):
                    suppress = self._handle_key_event(w_param, int(kb.vkCode))
                    if suppress:
                        return 1
            return user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

        self._hook_proc = HOOKPROC(low_level_proc)
        self._hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, None, 0)
        self._ready.set()

        if not self._hook_handle:
            log.error("Failed to install WH_KEYBOARD_LL hook (err=%s)", ctypes.GetLastError())
            return

        msg = wt.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if self._hook_handle:
                user32.UnhookWindowsHookEx(self._hook_handle)
                self._hook_handle = None

    def _handle_key_event(self, w_param: int, vk: int) -> bool:
        is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
        is_up = w_param in (WM_KEYUP, WM_SYSKEYUP)
        if not (is_down or is_up):
            return False

        fire_press = False
        fire_release = False
        fire_cancel = False
        suppress = False
        mask_alt_win = False

        with self._lock:
            if self._paused:
                return False

            # Esc cancels active recording without forwarding Esc to the active app
            if is_down and vk == VK_ESCAPE and self._is_recording_fn():
                self._combo_active = False
                fire_cancel = True
                suppress = True
            elif is_down:
                self._pressed_vks.add(vk)
                if not self._combo_active and self._spec.matches(self._pressed_vks):
                    self._combo_active = True
                    fire_press = True
                    if vk in self._spec.trigger_vks:
                        self._suppressed_vks.add(vk)
                        suppress = True
                        if self._pressed_vks & ALT_OR_WIN_VKS:
                            mask_alt_win = True
                elif self._combo_active and vk in self._suppressed_vks:
                    # Suppress OS auto-repeat of the trigger key while held
                    suppress = True
            elif is_up:
                self._pressed_vks.discard(vk)
                if vk in self._suppressed_vks:
                    self._suppressed_vks.discard(vk)
                    suppress = True
                if self._combo_active and not self._spec.matches(self._pressed_vks):
                    self._combo_active = False
                    fire_release = True

        # Prevent Windows from focusing the app menu bar (Alt) or opening Start Menu (Win)
        if mask_alt_win:
            self._send_menu_mask_key()

        # Invoke callbacks outside the hook lock
        if fire_cancel:
            self._safe_call(self._on_cancel)
        elif fire_press:
            self._safe_call(self._on_press)
        elif fire_release:
            self._safe_call(self._on_release)

        return suppress

    @staticmethod
    def _send_menu_mask_key() -> None:
        if sys.platform != "win32":
            return
        try:
            # keybd_event with unassigned VK 0xE8 marks Alt/Win as "used in a combo"
            user32 = ctypes.windll.user32
            user32.keybd_event(VK_MENU_MASK, 0, 0, 0)
            user32.keybd_event(VK_MENU_MASK, 0, 0x0002, 0)
        except Exception:
            pass

    @staticmethod
    def _safe_call(fn: Callable[[], None]) -> None:
        try:
            fn()
        except Exception:
            log.exception("Error in hotkey callback")
