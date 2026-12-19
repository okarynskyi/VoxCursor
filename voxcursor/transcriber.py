"""Real-time speech-to-text streaming client using Gemini Transcribe Live 1."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from dataclasses import dataclass
from typing import Callable, Optional

from google import genai
from google.genai import types

from .config import AppConfig
from .security import scrub_secrets

log = logging.getLogger(__name__)


@dataclass
class TranscriptAccumulator:
    """Tracks finalized and interim transcript state for SMART vs VERBATIM modes."""

    mode: str = "SMART"
    final_text: str = ""
    interim_text: str = ""

    def on_interim(self, text: Optional[str]) -> str:
        self.interim_text = (text or "").strip()
        return self.preview_text

    def on_final(self, text: Optional[str]) -> str:
        cleaned = (text or "").strip()
        if self.mode == "SMART":
            # In SMART mode, server_content.input_transcription.text returns
            # the full cumulative transcript for the session — always REPLACE.
            self.final_text = cleaned
        else:
            # In VERBATIM mode, each finalized turn is a segment — APPEND.
            if cleaned:
                self.final_text = f"{self.final_text} {cleaned}".strip() if self.final_text else cleaned
        self.interim_text = ""
        return self.final_text

    @property
    def preview_text(self) -> str:
        if self.mode == "SMART":
            if self.final_text and self.interim_text:
                return f"{self.final_text} · {self.interim_text}"
            return self.interim_text or self.final_text
        if self.final_text and self.interim_text:
            return f"{self.final_text} {self.interim_text}"
        return self.final_text or self.interim_text

    @property
    def result_text(self) -> str:
        return self.final_text or self.interim_text


def build_live_config(config: AppConfig) -> types.LiveConnectConfig:
    """Construct LiveConnectConfig for Gemini Transcribe Live."""
    kwargs: dict = {"mode": config.mode}
    if config.language_codes:
        kwargs["language_codes"] = list(config.language_codes)
    vocab = [w.strip() for w in config.custom_vocabulary if w.strip()][:1000]
    if vocab:
        kwargs["custom_vocabulary"] = vocab

    return types.LiveConnectConfig(
        response_modalities=["TEXT"],
        input_audio_transcription=types.AudioTranscriptionConfig(**kwargs),
    )


class LiveTranscriptionSession:
    """Manages one streaming dictation session in a background asyncio thread."""

    def __init__(
        self,
        config: AppConfig,
        on_connected: Callable[[], None],
        on_preview: Callable[[str, str], None],  # (final_text, interim_text)
        on_completed: Callable[[str], None],
        on_error: Callable[[str], None],
    ) -> None:
        self._config = config
        self._on_connected = on_connected
        self._on_preview = on_preview
        self._on_completed = on_completed
        self._on_error = on_error

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._audio_queue: Optional[asyncio.Queue[Optional[bytes]]] = None
        self._cancel_event: Optional[asyncio.Event] = None
        self._thread: Optional[threading.Thread] = None
        self._started = threading.Event()
        self._closing = False
        self._cancelled = False

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run_thread, name="GeminiLiveSession", daemon=True)
        self._thread.start()
        self._started.wait(timeout=3.0)

    def push_audio(self, pcm_bytes: bytes) -> None:
        loop = self._loop
        queue = self._audio_queue
        if loop is None or queue is None or self._closing or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(queue.put_nowait, pcm_bytes)
        except RuntimeError:
            pass

    def finish(self) -> None:
        """Signal end of microphone input; flush and wait for final transcript."""
        self._closing = True
        loop = self._loop
        queue = self._audio_queue
        if loop is not None and queue is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(queue.put_nowait, None)
            except RuntimeError:
                pass

    def cancel(self) -> None:
        """Abort session immediately without delivering final transcript."""
        self._cancelled = True
        self._closing = True
        loop = self._loop
        if loop is not None and not loop.is_closed():
            if self._cancel_event is not None:
                try:
                    loop.call_soon_threadsafe(self._cancel_event.set)
                except RuntimeError:
                    pass
            if self._audio_queue is not None:
                try:
                    loop.call_soon_threadsafe(self._audio_queue.put_nowait, None)
                except RuntimeError:
                    pass

    def _run_thread(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._audio_queue = asyncio.Queue()
        self._cancel_event = asyncio.Event()
        self._started.set()
        try:
            self._loop.run_until_complete(self._session_main())
        except Exception as exc:
            if not self._cancelled:
                log.exception("Live transcription session error")
                self._on_error(self._format_error(exc))
        finally:
            try:
                self._loop.close()
            except Exception:
                pass

    async def _session_main(self) -> None:
        api_key = self._config.effective_api_key
        if not api_key:
            self._on_error("Не вказано Gemini API Key. Відкрийте Налаштування.")
            return

        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        live_config = build_live_config(self._config)
        acc = TranscriptAccumulator(mode=self._config.mode)

        audio_ended = asyncio.Event()
        turn_finalized = asyncio.Event()
        has_unfinalized_audio = False

        assert self._audio_queue is not None
        assert self._cancel_event is not None

        async with client.aio.live.connect(model=self._config.model, config=live_config) as session:
            if self._cancel_event.is_set():
                return
            self._on_connected()

            async def sender() -> None:
                nonlocal has_unfinalized_audio
                while not self._cancel_event.is_set():
                    chunk = await self._audio_queue.get()
                    if chunk is None:
                        break
                    has_unfinalized_audio = True
                    turn_finalized.clear()
                    blob = types.Blob(data=chunk, mime_type="audio/pcm;rate=16000")
                    await session.send_realtime_input(audio=blob)

                if not self._cancel_event.is_set():
                    with contextlib.suppress(Exception):
                        await session.send_realtime_input(audio_stream_end=True)
                    audio_ended.set()

            async def receiver() -> None:
                nonlocal has_unfinalized_audio
                while not self._cancel_event.is_set():
                    async for msg in session.receive():
                        if self._cancel_event.is_set():
                            return
                        if msg.go_away:
                            log.warning("Received GoAway from Gemini Live: %s", msg.go_away)
                            return
                        sc = msg.server_content
                        if not sc:
                            continue
                        if sc.interim_input_transcription is not None:
                            acc.on_interim(sc.interim_input_transcription.text)
                            self._on_preview(acc.final_text, acc.interim_text)
                        if sc.input_transcription is not None:
                            acc.on_final(sc.input_transcription.text)
                            self._on_preview(acc.final_text, acc.interim_text)
                        if sc.turn_complete or sc.generation_complete:
                            has_unfinalized_audio = False
                            turn_finalized.set()
                            if audio_ended.is_set():
                                return
                    if audio_ended.is_set():
                        return

            sender_task = asyncio.create_task(sender())
            receiver_task = asyncio.create_task(receiver())
            cancel_task = asyncio.create_task(self._cancel_event.wait())

            try:
                # Wait until either audio ends, receiver exits, or cancelled
                await asyncio.wait(
                    {sender_task, receiver_task, cancel_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )

                if self._cancel_event.is_set():
                    return

                if not sender_task.done():
                    sender_task.cancel()

                if not receiver_task.done():
                    # Audio finished; wait briefly for final SMART transcript to flush
                    wait_seconds = 5.0 if (has_unfinalized_audio or acc.interim_text) else 0.7
                    try:
                        await asyncio.wait_for(asyncio.shield(receiver_task), timeout=wait_seconds)
                    except asyncio.TimeoutError:
                        log.debug("Flush timeout reached; using accumulated transcript")
            finally:
                for task in (sender_task, receiver_task, cancel_task):
                    if not task.done():
                        task.cancel()
                        with contextlib.suppress(asyncio.CancelledError, Exception):
                            await task

        if not self._cancelled:
            self._on_completed(acc.result_text.strip())

    @staticmethod
    def _format_error(exc: Exception) -> str:
        msg = scrub_secrets(str(exc))
        low = msg.lower()
        if "api key" in low or "401" in low or "403" in low or "unauthenticated" in low or "permission" in low:
            return "Недійсний або заблокований Gemini API Key."
        if "429" in low or "quota" in low or "resource_exhausted" in low:
            return "Перевищено ліміт запитів (quota) Gemini API."
        if "1008" in low or "not found" in low or "404" in low:
            return f"Модель недоступна для цього API-ключа ({msg[:100]})."
        return f"Помилка з'єднання: {msg[:140]}"


def test_api_connection(api_key: str, model: str) -> tuple[bool, str]:
    """Quickly verify that API key + Live Transcribe model can open a session."""
    key = api_key.strip()
    if not key:
        return False, "Введіть Gemini API Key."

    async def _probe() -> None:
        client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
        cfg = types.LiveConnectConfig(
            response_modalities=["TEXT"],
            input_audio_transcription=types.AudioTranscriptionConfig(mode="SMART"),
        )
        async with client.aio.live.connect(model=model, config=cfg):
            pass

    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(asyncio.wait_for(_probe(), timeout=10.0))
        return True, f"Підключення успішне! Модель {model} готова до роботи."
    except Exception as exc:
        return False, LiveTranscriptionSession._format_error(exc)
    finally:
        loop.close()
