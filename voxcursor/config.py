"""Application configuration (with Windows DPAPI key encryption) and autostart management."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from . import APP_NAME
from .security import DPAPI_PREFIX, protect_secret, unprotect_secret

SUPPORTED_MODELS = [
    ("gemini-transcribe-live-1", "Gemini Transcribe Live 1 (рекомендовано)"),
    ("gemini-3.5-transcribe-live", "Gemini 3.5 Transcribe Live"),
]

LANGUAGE_PRESETS: list[tuple[list[str], str]] = [
    ([], "Автовизначення (укр + англ IT-терміни, 88 мов)"),
    (["uk-UA"], "Тільки українська (uk-UA)"),
    (["uk-UA", "en-US"], "Українська + Англійська (uk-UA, en-US)"),
    (["en-US"], "Тільки англійська (en-US)"),
]


def get_config_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        base = Path(appdata) / APP_NAME
    else:
        base = Path.home() / f".{APP_NAME.lower()}"
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_config_path() -> Path:
    return get_config_dir() / "config.json"


@dataclass
class AppConfig:
    api_key: str = ""
    model: str = "gemini-transcribe-live-1"
    mode: str = "SMART"  # "SMART" | "VERBATIM"
    activation_mode: str = "toggle"  # "toggle" | "push_to_talk"
    hotkey: str = "Alt+Space"
    language_codes: list[str] = field(default_factory=list)
    custom_vocabulary: list[str] = field(default_factory=list)
    input_device: Optional[int] = None
    restore_clipboard: bool = True
    append_trailing_space: bool = False
    play_sounds: bool = True
    autostart: bool = False
    overlay_position: str = "bottom"  # "bottom" | "top"

    @property
    def effective_api_key(self) -> str:
        return (self.api_key or os.environ.get("GEMINI_API_KEY") or "").strip()

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "AppConfig":
        cfg_path = path or get_config_path()
        if not cfg_path.exists():
            return cls()
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            return cls()
        if not isinstance(raw, dict):
            return cls()

        valid_fields = cls.__dataclass_fields__.keys()
        filtered = {k: v for k, v in raw.items() if k in valid_fields}

        # Decrypt DPAPI-protected API key (or migrate legacy plaintext key on disk)
        raw_key = str(filtered.get("api_key") or "")
        needs_migration = bool(raw_key) and not raw_key.startswith(DPAPI_PREFIX) and sys.platform == "win32"
        filtered["api_key"] = unprotect_secret(raw_key)

        # Normalize fields safely
        if filtered.get("mode") not in ("SMART", "VERBATIM"):
            filtered["mode"] = "SMART"
        if filtered.get("activation_mode") not in ("toggle", "push_to_talk"):
            filtered["activation_mode"] = "toggle"
        if filtered.get("overlay_position") not in ("bottom", "top"):
            filtered["overlay_position"] = "bottom"
        if not isinstance(filtered.get("language_codes", []), list):
            filtered["language_codes"] = []
        if not isinstance(filtered.get("custom_vocabulary", []), list):
            filtered["custom_vocabulary"] = []

        instance = cls(**filtered)
        if needs_migration and instance.api_key:
            try:
                instance.save(cfg_path)
            except Exception:
                pass
        return instance

    def save(self, path: Optional[Path] = None) -> Path:
        cfg_path = path or get_config_path()
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        payload = asdict(self)
        if payload.get("api_key"):
            payload["api_key"] = protect_secret(str(payload["api_key"]))
        cfg_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return cfg_path


def set_windows_autostart(enabled: bool) -> tuple[bool, str]:
    """Register or unregister VoxCursor in HKCU\\...\\Run."""
    if sys.platform != "win32":
        return False, "Автозапуск підтримується лише на Windows."

    import winreg

    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}"'
                else:
                    exe = Path(sys.executable)
                    pythonw = exe.with_name("pythonw.exe")
                    runner = pythonw if pythonw.exists() else exe
                    run_py = Path(__file__).resolve().parent.parent / "run.py"
                    cmd = f'"{runner}" "{run_py}"'
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
        return True, ""
    except OSError as exc:
        return False, str(exc)
