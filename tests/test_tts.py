"""Unit tests for non-blocking TTS execution, instant cancellation, and backend fallback."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

from wthdic.tts import TTSBackend, TTSController


class _FakeSubprocessBackend(TTSBackend):
    """Deterministic test backend backed by a real Python subprocess (no audio)."""

    def __init__(self, name: str, script: str) -> None:
        self.name = name
        self._script = script
        self.spawned: list[subprocess.Popen[bytes]] = []
        self.spoken_texts: list[str] = []
        self.cancel_count = 0

    def is_available(self) -> bool:
        return True

    def spawn(self, text: str, rate: int | None = None) -> subprocess.Popen[bytes]:
        self.spoken_texts.append(text)
        kwargs: dict[str, object] = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if os.name == "posix":
            kwargs["start_new_session"] = True
        proc = subprocess.Popen([sys.executable, "-c", self._script], **kwargs)
        self.spawned.append(proc)
        return proc

    def on_cancel(self) -> None:
        self.cancel_count += 1


def test_stop_immediately_terminates_active_speech_and_suppresses_callback() -> None:
    slow = _FakeSubprocessBackend("slow", "import time; time.sleep(10)")
    tts = TTSController(enabled=True, backends=[slow])

    callback_events: list[bool] = []
    started = tts.speak("Long narration", on_complete=callback_events.append)
    assert started is True
    assert len(slow.spawned) == 1
    proc = slow.spawned[0]
    assert proc.poll() is None

    t0 = time.monotonic()
    tts.stop()
    elapsed = time.monotonic() - t0

    assert elapsed < 1.0, f"stop() took too long: {elapsed:.2f}s"
    assert proc.poll() is not None, "Speech subprocess must be terminated and reaped"
    assert slow.cancel_count == 1
    assert tts.is_speaking is False

    # Give watcher thread a moment to notice exit; callback must NOT fire after cancel.
    time.sleep(0.1)
    assert callback_events == []
    tts.close()


def test_new_speak_cancels_previous_utterance_and_completes_latest() -> None:
    slow = _FakeSubprocessBackend("slow", "import time; time.sleep(10)")
    fast = _FakeSubprocessBackend("fast", "import time; time.sleep(0.05)")

    # First call uses slow; then swap backend list behavior via a single dynamic backend.
    class _SwitchingBackend(_FakeSubprocessBackend):
        def spawn(self, text: str, rate: int | None = None) -> subprocess.Popen[bytes]:
            if text == "first":
                return slow.spawn(text, rate)
            return fast.spawn(text, rate)

    backend = _SwitchingBackend("switch", "")
    tts = TTSController(enabled=True, backends=[backend])

    first_done: list[bool] = []
    second_done = threading.Event()
    second_result: list[bool] = []

    tts.speak("first", on_complete=first_done.append)
    assert slow.spawned[0].poll() is None

    tts.speak(
        "second",
        on_complete=lambda ok: (second_result.append(ok), second_done.set()),
    )

    assert slow.spawned[0].poll() is not None, "First utterance should be killed immediately"
    assert second_done.wait(timeout=2.0), "Second utterance should complete cleanly"
    assert second_result == [True]
    assert first_done == []
    tts.close()


def test_automatic_fallback_when_primary_backend_fails() -> None:
    broken_primary = _FakeSubprocessBackend("pyttsx3-broken", "import sys; sys.exit(1)")
    healthy_fallback = _FakeSubprocessBackend("os-fallback", "import time; time.sleep(0.05)")
    tts = TTSController(enabled=True, backends=[broken_primary, healthy_fallback])

    done = threading.Event()
    results: list[bool] = []

    started = tts.speak(
        "Fallback narration works",
        on_complete=lambda ok: (results.append(ok), done.set()),
    )
    assert started is True
    assert done.wait(timeout=3.0), "Fallback backend should finish speaking"
    assert results == [True]
    assert broken_primary.spoken_texts == ["Fallback narration works"]
    assert healthy_fallback.spoken_texts == ["Fallback narration works"]
    assert tts.active_backend_name == "os-fallback"
    tts.close()


def test_mute_stops_speech_and_blocks_new_utterances() -> None:
    slow = _FakeSubprocessBackend("slow", "import time; time.sleep(10)")
    tts = TTSController(enabled=True, backends=[slow])

    assert tts.speak("Hello") is True
    proc = slow.spawned[0]

    new_enabled = tts.toggle_mute()
    assert new_enabled is False
    assert proc.poll() is not None
    assert tts.speak("Should not play") is False
    assert len(slow.spawned) == 1
    tts.close()
