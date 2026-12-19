"""NumPy-free microphone audio capture (16 kHz mono 16-bit PCM) and UI sound cues."""

from __future__ import annotations

import array
import logging
import math
import threading
from typing import Callable, Optional

import sounddevice as sd

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
CHANNELS = 1
CHUNK_MS = 100
BLOCK_SIZE = int(SAMPLE_RATE * CHUNK_MS / 1000)  # 1600 samples = 3200 bytes

_TONE_CACHE: dict[str, bytes] = {}


def list_input_devices() -> list[tuple[int, str]]:
    """Return deduplicated list of (device_index, display_name) for input mics."""
    try:
        devices = sd.query_devices()
        hostapis = sd.query_hostapis()
    except Exception as exc:
        log.warning("Could not query audio devices: %s", exc)
        return []

    default_api_idx = sd.default.hostapi
    preferred: list[tuple[int, str]] = []
    fallback: list[tuple[int, str]] = []
    seen_names: set[str] = set()

    for idx, dev in enumerate(devices):
        if dev.get("max_input_channels", 0) <= 0:
            continue
        name = str(dev.get("name", f"Device {idx}")).strip()
        api_idx = dev.get("hostapi", -1)
        api_name = hostapis[api_idx]["name"] if 0 <= api_idx < len(hostapis) else ""

        if api_idx == default_api_idx:
            if name not in seen_names:
                seen_names.add(name)
                preferred.append((idx, name))
        else:
            label = f"{name} ({api_name})" if api_name else name
            fallback.append((idx, label))

    return preferred if preferred else fallback


def compute_pcm16_level(pcm_bytes: bytes) -> float:
    """Compute normalized [0.0, 1.0] RMS audio level from 16-bit LE PCM bytes without NumPy."""
    if len(pcm_bytes) < 2:
        return 0.0
    samples = array.array("h")
    # Ensure even byte length for int16 unpacking
    even_len = len(pcm_bytes) & ~1
    samples.frombytes(pcm_bytes[:even_len])
    sub = samples[::2]
    if not sub:
        return 0.0
    mean_sq = sum(s * s for s in sub) / len(sub)
    rms = math.sqrt(mean_sq) / 32768.0
    return min(1.0, rms * 5.5)


class AudioCapture:
    """Streams 16 kHz 16-bit LE mono PCM chunks using RawInputStream (zero NumPy overhead)."""

    def __init__(
        self,
        on_chunk: Callable[[bytes, float], None],
        device: Optional[int] = None,
    ) -> None:
        self._on_chunk = on_chunk
        self._device = device
        self._stream: Optional[sd.RawInputStream] = None
        self._lock = threading.Lock()
        self._running = False

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
            try:
                self._stream = self._open_stream(self._device)
                self._stream.start()
            except Exception as exc:
                if self._device is not None:
                    log.warning("Failed to open mic %s (%s), falling back to default", self._device, exc)
                    self._stream = self._open_stream(None)
                    self._stream.start()
                else:
                    self._running = False
                    raise

    def _open_stream(self, device: Optional[int]) -> sd.RawInputStream:
        return sd.RawInputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            blocksize=BLOCK_SIZE,
            device=device,
            callback=self._callback,
        )

    def _callback(self, indata, frames: int, time_info, status) -> None:  # noqa: ANN001
        if status:
            log.debug("Audio input status: %s", status)
        if not self._running:
            return
        pcm_bytes = bytes(indata)
        level = compute_pcm16_level(pcm_bytes)
        try:
            self._on_chunk(pcm_bytes, level)
        except Exception:
            log.exception("Error in audio chunk callback")

    def stop(self) -> None:
        with self._lock:
            self._running = False
            stream = self._stream
            self._stream = None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass


def _make_tone_pcm16(freqs: list[float], duration_ms: int, volume: float = 0.08) -> bytes:
    """Synthesize a smooth 24 kHz 16-bit mono PCM chime without NumPy."""
    sr = 24000
    n = int(sr * duration_ms / 1000)
    if n <= 0 or not freqs:
        return b""
    fade = min(n // 4, int(sr * 0.01))
    scale = 32767.0 * volume
    two_pi_over_sr = 2.0 * math.pi / sr

    out = array.array("h")
    for f in freqs:
        omega = two_pi_over_sr * f
        for i in range(n):
            if fade > 0 and i < fade:
                env = i / fade
            elif fade > 0 and i >= n - fade:
                env = (n - 1 - i) / fade
            else:
                env = 1.0
            val = int(math.sin(omega * i) * env * scale)
            out.append(max(-32768, min(32767, val)))
    return out.tobytes()


def _get_cue_pcm(kind: str) -> bytes:
    if kind in _TONE_CACHE:
        return _TONE_CACHE[kind]
    if kind == "start":
        pcm = _make_tone_pcm16([587.33, 880.0], 55, volume=0.07)
    elif kind == "stop":
        pcm = _make_tone_pcm16([783.99, 523.25], 55, volume=0.07)
    elif kind == "cancel":
        pcm = _make_tone_pcm16([392.0, 311.13], 65, volume=0.07)
    elif kind == "error":
        pcm = _make_tone_pcm16([260.0, 220.0], 90, volume=0.09)
    else:
        return b""
    _TONE_CACHE[kind] = pcm
    return pcm


def play_cue(kind: str) -> None:
    """Play a gentle, non-blocking UI cue sound ('start', 'stop', 'cancel', 'error')."""
    pcm = _get_cue_pcm(kind)
    if not pcm:
        return

    def _play() -> None:
        try:
            with sd.RawOutputStream(samplerate=24000, channels=1, dtype="int16") as stream:
                stream.write(pcm)
        except Exception:
            pass

    threading.Thread(target=_play, daemon=True).start()
