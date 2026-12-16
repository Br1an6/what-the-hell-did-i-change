"""Non-blocking, instantly interruptible text-to-speech engine for wthdic."""

from __future__ import annotations

import abc
import argparse
import atexit
import contextlib
import importlib.util
import os
import shutil
import signal
import subprocess
import sys
import threading
import weakref
from collections.abc import Callable


def _terminate_process(proc: subprocess.Popen[bytes], grace_seconds: float = 0.15) -> None:
    """Immediately terminate a speech subprocess (and its process group) without leaving orphans."""
    if proc.poll() is not None:
        return

    # On POSIX we start speech subprocesses in their own session/process group so
    # terminating the group cleans up any nested audio helper processes too.
    use_pg = os.name == "posix"
    try:
        if use_pg:
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
    except ProcessLookupError:
        return
    except OSError:
        try:
            proc.terminate()
        except OSError:
            return

    try:
        proc.wait(timeout=grace_seconds)
        return
    except subprocess.TimeoutExpired:
        pass

    try:
        if use_pg:
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except (ProcessLookupError, OSError):
        pass

    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=0.5)


class TTSBackend(abc.ABC):
    """Abstract interface for subprocess-isolated speech synthesis backends."""

    name: str

    @abc.abstractmethod
    def is_available(self) -> bool:
        """Return True if this backend can be used on the current system."""

    @abc.abstractmethod
    def spawn(self, text: str, rate: int | None = None) -> subprocess.Popen[bytes]:
        """Spawn a non-blocking subprocess that speaks `text` and exits when finished."""

    def on_cancel(self) -> None:  # noqa: B027
        """Optional hook called right after the subprocess is terminated."""


def _popen_kwargs() -> dict[str, object]:
    kwargs: dict[str, object] = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if os.name == "posix":
        kwargs["start_new_session"] = True
    return kwargs


class Pyttsx3Backend(TTSBackend):
    """Cross-platform default backend running pyttsx3 inside an isolated worker subprocess.

    Running pyttsx3 in a child process guarantees that OS audio/GUI run loops never
    block Textual's event loop and can be terminated instantaneously on step switch,
    mute, or exit.
    """

    name = "pyttsx3"

    def is_available(self) -> bool:
        return importlib.util.find_spec("pyttsx3") is not None

    def spawn(self, text: str, rate: int | None = None) -> subprocess.Popen[bytes]:
        cmd = [sys.executable, "-m", "wthdic.tts", "--speak-pyttsx3"]
        if rate is not None:
            cmd.extend(["--rate", str(rate)])
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            **_popen_kwargs(),
        )
        assert proc.stdin is not None
        try:
            proc.stdin.write(text.encode("utf-8"))
            proc.stdin.close()
        except BrokenPipeError:
            pass
        return proc


class MacOSSayBackend(TTSBackend):
    """Native macOS `say` subprocess fallback."""

    name = "macos-say"

    def is_available(self) -> bool:
        return sys.platform == "darwin" and shutil.which("say") is not None

    def spawn(self, text: str, rate: int | None = None) -> subprocess.Popen[bytes]:
        cmd = ["say"]
        if rate is not None:
            cmd.extend(["-r", str(rate)])
        # Guard against text beginning with '-' being parsed as a flag.
        safe_text = f" {text}" if text.startswith("-") else text
        cmd.append(safe_text)
        return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, **_popen_kwargs())


class LinuxSubprocessBackend(TTSBackend):
    """Native Linux TTS fallback supporting espeak-ng, espeak, and spd-say."""

    def __init__(self, binary: str | None = None) -> None:
        self._binary = binary
        self.name = binary or "linux-tts"

    def _resolve_binary(self) -> str | None:
        if self._binary:
            return shutil.which(self._binary)
        for candidate in ("espeak-ng", "espeak", "spd-say"):
            found = shutil.which(candidate)
            if found:
                self._binary = candidate
                self.name = candidate
                return found
        return None

    def is_available(self) -> bool:
        if not sys.platform.startswith("linux"):
            return False
        return self._resolve_binary() is not None

    def spawn(self, text: str, rate: int | None = None) -> subprocess.Popen[bytes]:
        binary = self._resolve_binary()
        if not binary:
            raise RuntimeError("No Linux TTS binary found (espeak-ng, espeak, spd-say)")

        base_name = os.path.basename(binary)
        if base_name == "spd-say":
            cmd = [binary, "--wait", "--", text]
            return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, **_popen_kwargs())

        cmd = [binary]
        if rate is not None:
            cmd.extend(["-s", str(rate)])
        cmd.extend(["--", text])
        return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, **_popen_kwargs())

    def on_cancel(self) -> None:
        if self._binary == "spd-say":
            found = shutil.which("spd-say")
            if found:
                with contextlib.suppress(OSError):
                    subprocess.run(
                        [found, "--cancel"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=0.5,
                        check=False,
                    )


class WindowsPowerShellBackend(TTSBackend):
    """Native Windows fallback via PowerShell System.Speech."""

    name = "windows-sapi"

    def is_available(self) -> bool:
        return sys.platform == "win32" and shutil.which("powershell") is not None

    def spawn(self, text: str, rate: int | None = None) -> subprocess.Popen[bytes]:
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$t = [Console]::In.ReadToEnd(); "
            "$s.Speak($t);"
        )
        proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-Command", script],
            stdin=subprocess.PIPE,
            **_popen_kwargs(),
        )
        assert proc.stdin is not None
        try:
            proc.stdin.write(text.encode("utf-8"))
            proc.stdin.close()
        except BrokenPipeError:
            pass
        return proc


def discover_backends() -> list[TTSBackend]:
    """Return available TTS backends ordered with pyttsx3 first, then OS-native fallbacks."""
    candidates: list[TTSBackend] = [
        Pyttsx3Backend(),
        MacOSSayBackend(),
        LinuxSubprocessBackend("espeak-ng"),
        LinuxSubprocessBackend("espeak"),
        LinuxSubprocessBackend("spd-say"),
        WindowsPowerShellBackend(),
    ]
    return [backend for backend in candidates if backend.is_available()]


class TTSController:
    """Thread-safe, non-blocking TTS manager with instant cancellation and automatic fallback."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        rate: int | None = None,
        backends: list[TTSBackend] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._enabled = enabled
        self._rate = rate
        self._backends: list[TTSBackend] = (
            list(backends) if backends is not None else discover_backends()
        )
        self._failed_backends: set[str] = set()
        self._current_proc: subprocess.Popen[bytes] | None = None
        self._current_backend: TTSBackend | None = None
        self._generation: int = 0
        self._speaking: bool = False
        self._closed: bool = False

        # Use a weakref so instances are still garbage-collected in tests.
        self_ref = weakref.ref(self)

        def _cleanup() -> None:
            inst = self_ref()
            if inst is not None:
                inst.stop()

        self._atexit_handler = _cleanup
        atexit.register(_cleanup)

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    @property
    def is_speaking(self) -> bool:
        with self._lock:
            return self._speaking

    @property
    def has_backend(self) -> bool:
        with self._lock:
            return self._pick_backend_locked() is not None

    @property
    def active_backend_name(self) -> str | None:
        with self._lock:
            backend = self._pick_backend_locked()
            return backend.name if backend else None

    def set_enabled(self, enabled: bool) -> None:
        """Enable or mute voice output; muting immediately cancels active speech."""
        with self._lock:
            self._enabled = enabled
        if not enabled:
            self.stop()

    def toggle_mute(self) -> bool:
        """Toggle voice output and return the new `enabled` state."""
        with self._lock:
            self._enabled = not self._enabled
            new_state = self._enabled
        if not new_state:
            self.stop()
        return new_state

    def _pick_backend_locked(self) -> TTSBackend | None:
        for backend in self._backends:
            if backend.name not in self._failed_backends and backend.is_available():
                return backend
        return None

    def speak(
        self,
        text: str,
        *,
        on_complete: Callable[[bool], None] | None = None,
    ) -> bool:
        """Speak `text` asynchronously, immediately interrupting any previous utterance.

        Returns True if a speech process was started, False if muted, closed,
        blank, or no TTS backend is available.

        `on_complete(completed_normally)` is invoked from a background watcher thread
        only when speech finishes cleanly (True) or all backends fail (False); it is
        NOT invoked when superseded by `stop()` or a newer `speak()` call.
        """
        cleaned = text.strip()
        if not cleaned:
            return False

        # Cancel any currently active utterance first so audio never overlaps.
        self.stop()

        with self._lock:
            if not self._enabled or self._closed:
                return False
            self._generation += 1
            generation = self._generation

        return self._start_with_fallback(cleaned, generation, on_complete)

    def _start_with_fallback(
        self,
        text: str,
        generation: int,
        on_complete: Callable[[bool], None] | None,
    ) -> bool:
        while True:
            with self._lock:
                if generation != self._generation or not self._enabled or self._closed:
                    return False
                backend = self._pick_backend_locked()
                if backend is None:
                    self._speaking = False
                    return False

            try:
                proc = backend.spawn(text, rate=self._rate)
            except OSError:
                with self._lock:
                    self._failed_backends.add(backend.name)
                continue

            with self._lock:
                if generation != self._generation or not self._enabled or self._closed:
                    # Cancelled while spawning — kill immediately.
                    _terminate_process(proc)
                    return False
                self._current_proc = proc
                self._current_backend = backend
                self._speaking = True

            watcher = threading.Thread(
                target=self._watch_process,
                args=(proc, backend, text, generation, on_complete),
                daemon=True,
                name=f"wthdic-tts-watch-{generation}",
            )
            watcher.start()
            return True

    def _watch_process(
        self,
        proc: subprocess.Popen[bytes],
        backend: TTSBackend,
        text: str,
        generation: int,
        on_complete: Callable[[bool], None] | None,
    ) -> None:
        returncode = proc.wait()

        should_retry = False
        completed = False

        with self._lock:
            if generation != self._generation:
                # Interrupted/cancelled by user — ignore exit status and suppress callback.
                return

            if self._current_proc is proc:
                self._current_proc = None
                self._current_backend = None

            if returncode == 0:
                self._speaking = False
                completed = True
            else:
                # Backend failed unexpectedly — demote it and try fallback backend.
                self._failed_backends.add(backend.name)
                if self._pick_backend_locked() is not None:
                    should_retry = True
                else:
                    self._speaking = False

        if should_retry:
            started = self._start_with_fallback(text, generation, on_complete)
            if not started and on_complete is not None:
                on_complete(False)
            return

        if on_complete is not None:
            on_complete(completed)

    def stop(self) -> None:
        """Immediately stop any active speech synthesis and reap the subprocess."""
        with self._lock:
            self._generation += 1
            proc = self._current_proc
            backend = self._current_backend
            self._current_proc = None
            self._current_backend = None
            self._speaking = False

        if proc is not None:
            _terminate_process(proc)
        if backend is not None:
            backend.on_cancel()

    def close(self) -> None:
        """Shut down the controller, terminating any running speech subprocess."""
        with self._lock:
            self._closed = True
        self.stop()
        with contextlib.suppress(Exception):
            atexit.unregister(self._atexit_handler)


def _run_pyttsx3_worker(rate: int | None) -> int:
    """Subprocess entrypoint that reads UTF-8 text from stdin and speaks via pyttsx3."""
    text = sys.stdin.read().strip()
    if not text:
        return 0

    try:
        import pyttsx3

        engine = pyttsx3.init()
        if rate is not None:
            engine.setProperty("rate", rate)
        engine.say(text)
        engine.runAndWait()
        return 0
    except Exception:
        return 1


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="wthdic isolated TTS worker")
    parser.add_argument("--speak-pyttsx3", action="store_true")
    parser.add_argument("--rate", type=int, default=None)
    args = parser.parse_args(argv)
    if args.speak_pyttsx3:
        return _run_pyttsx3_worker(args.rate)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
