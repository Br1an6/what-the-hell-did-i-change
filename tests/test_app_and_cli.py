"""Async Textual TUI tests and CLI smoke tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from wthdic.app import StepJumpModal, WalkthroughApp
from wthdic.cli import app as cli_app
from wthdic.demo_data import get_demo_walkthrough
from wthdic.tts import TTSController


@pytest.mark.asyncio
async def test_tui_navigation_jump_modal_and_responsive_layout() -> None:
    demo = get_demo_walkthrough()
    tts = TTSController(enabled=False, backends=[])
    tui = WalkthroughApp(demo, no_voice=True, tts=tts, fallback_delay_seconds=0.15)

    async with tui.run_test(size=(120, 36)) as pilot:
        assert tui.step_index == 0

        # Next step via 'n' and right arrow
        await pilot.press("n")
        assert tui.step_index == 1
        await pilot.press("right")
        assert tui.step_index == 2

        # Previous step via 'p' and left arrow
        await pilot.press("p")
        assert tui.step_index == 1
        await pilot.press("left")
        assert tui.step_index == 0

        # Open quick step-jump modal via 'g' and jump to step index 3
        await pilot.press("g")
        await pilot.pause()
        assert isinstance(tui.screen, StepJumpModal)
        await pilot.press("down", "down", "down", "enter")
        await pilot.pause()
        assert not isinstance(tui.screen, StepJumpModal)
        assert tui.step_index == 3

        # Toggle mute via 'm'
        assert tui.tts.enabled is False
        await pilot.press("m")
        assert tui.tts.enabled is True
        await pilot.press("m")
        assert tui.tts.enabled is False

        # Toggle auto-advance via Space (should advance from step 3 -> step 4 on fallback timer)
        await pilot.press("space")
        assert tui.auto_advance is True
        await pilot.pause(0.35)
        assert tui.step_index == 4

        # Quit cleanly via 'q'
        await pilot.press("q")


@pytest.mark.asyncio
async def test_tui_narrow_terminal_stacks_bottom_split() -> None:
    demo = get_demo_walkthrough()
    tts = TTSController(enabled=False, backends=[])
    tui = WalkthroughApp(demo, no_voice=True, tts=tts)

    async with tui.run_test(size=(70, 30)) as pilot:
        await pilot.pause()
        split = tui.query_one("#bottom-split")
        assert split.has_class("stacked")
        await pilot.press("q")


def test_cli_schema_and_error_handling(tmp_path: Path) -> None:
    runner = CliRunner()

    # --version
    ver = runner.invoke(cli_app, ["--version"])
    assert ver.exit_code == 0
    assert "wthdic" in ver.stdout

    # schema prints valid JSON
    schema_res = runner.invoke(cli_app, ["schema"])
    assert schema_res.exit_code == 0
    parsed = json.loads(schema_res.stdout)
    assert "properties" in parsed
    assert "steps" in parsed["properties"]

    # missing file exits non-zero
    missing_res = runner.invoke(cli_app, ["play", str(tmp_path / "does_not_exist.json")])
    assert missing_res.exit_code == 1

    # invalid JSON exits with validation code 2
    bad_file = tmp_path / "bad.json"
    bad_file.write_text('{"title": "Missing diagram and steps"}', encoding="utf-8")
    bad_res = runner.invoke(cli_app, ["play", str(bad_file)])
    assert bad_res.exit_code == 2

    # validate command succeeds on valid walkthrough JSON and fails cleanly on invalid/missing
    good_file = tmp_path / "good.json"
    good_file.write_text(get_demo_walkthrough().model_dump_json(by_alias=True), encoding="utf-8")
    ok_val = runner.invoke(cli_app, ["validate", str(good_file)])
    assert ok_val.exit_code == 0
    assert "Valid walkthrough:" in ok_val.stdout

    bad_val = runner.invoke(cli_app, ["validate", str(bad_file)])
    assert bad_val.exit_code == 2

    missing_val = runner.invoke(cli_app, ["validate", str(tmp_path / "nope.json")])
    assert missing_val.exit_code == 1

    # Non-TTY play/demo exits cleanly without launching TUI or playing audio
    non_tty_play = runner.invoke(cli_app, ["play", str(good_file)])
    assert non_tty_play.exit_code == 1
    assert "requires an interactive terminal (TTY)" in non_tty_play.output

    non_tty_demo = runner.invoke(cli_app, ["demo"])
    assert non_tty_demo.exit_code == 1
    assert "requires an interactive terminal (TTY)" in non_tty_demo.output


def test_is_interactive_terminal_rejects_dumb_term(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    from wthdic.cli import _is_interactive_terminal

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setenv("TERM", "dumb")
    assert _is_interactive_terminal() is False

    monkeypatch.setenv("TERM", "xterm-256color")
    assert _is_interactive_terminal() is True


def test_format_explanation_renders_optional_references() -> None:
    from wthdic.app import format_explanation
    from wthdic.models import StepReference, WalkthroughStep

    step = WalkthroughStep(
        id=1,
        title="Update rate limiter",
        active_node="middleware",
        file_path="src/api/middleware.py",
        diff_hunk="+limit = 100",
        explanation=["Raises default quota."],
        example="Alice's first 2 calls pass; call 3 gets 429.",
        narration="We raised the default quota.",
        references=[
            StepReference(
                label="Rate Limit RFC",
                source="Google Docs",
                url="https://docs.google.com/document/d/abc",
            ),
            StepReference(label="checkout-service caller", source="Code RAG"),
        ],
    )
    rendered = format_explanation(step, "HTTP Middleware", "src/api/middleware.py")
    assert "Example" in rendered.plain
    assert "Alice's first 2 calls pass" in rendered.plain
    assert "Sources" in rendered.plain
    assert "[Google Docs] Rate Limit RFC" in rendered.plain
    assert "[Code RAG] checkout-service caller" in rendered.plain
    assert any(
        getattr(span.style, "link", None) == "https://docs.google.com/document/d/abc"
        for span in rendered.spans
    )

