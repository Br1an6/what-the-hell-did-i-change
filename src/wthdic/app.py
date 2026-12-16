"""Textual TUI player for interactive, animated, narrated diff walkthroughs."""

from __future__ import annotations

import contextlib

from rich.style import Style
from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.timer import Timer
from textual.widgets import Footer, OptionList, Static
from textual.widgets.option_list import Option

from wthdic.diagram import render_diagram
from wthdic.models import Walkthrough, WalkthroughStep
from wthdic.tts import TTSController


def format_diff_hunk(diff_hunk: str) -> Text:
    """Render a unified diff snippet with crisp syntax highlighting."""
    rendered = Text(no_wrap=False, overflow="fold")
    lines = diff_hunk.splitlines()

    for idx, line in enumerate(lines):
        if idx > 0:
            rendered.append("\n")

        if line.startswith(("diff --git", "index ")):
            rendered.append(line, style="bold blue")
        elif line.startswith(("--- ", "+++ ")):
            rendered.append(line, style="bold cyan")
        elif line.startswith("@@"):
            # Highlight hunk header and optional trailing function context.
            parts = line.split("@@", 2)
            if len(parts) == 3:
                rendered.append(f"@@{parts[1]}@@", style="bold magenta")
                if parts[2]:
                    rendered.append(parts[2], style="dim cyan")
            else:
                rendered.append(line, style="bold magenta")
        elif line.startswith("+"):
            rendered.append(line, style="bold #a6e3a1 on #122b1e")
        elif line.startswith("-"):
            rendered.append(line, style="bold #f38ba8 on #31171f")
        else:
            rendered.append(line, style="#cdd6f4")

    return rendered


def format_explanation(step: WalkthroughStep, node_label: str, file_hint: str) -> Text:
    """Render the 'What Changed & Why' panel content for a walkthrough step."""
    out = Text(no_wrap=False, overflow="fold")

    out.append(f"Step {step.id} ", style="bold #11111b on #89dceb")
    out.append(f"  {step.title}\n", style="bold bright_white")

    out.append("◆ ", style="bold bright_cyan")
    out.append(node_label, style="bold cyan")
    if file_hint:
        out.append(f"  ({file_hint})", style="dim white")
    out.append("\n\n")

    bullets = step.explanation_bullets
    for idx, bullet in enumerate(bullets):
        if idx > 0:
            out.append("\n")
        out.append("  ▸ ", style="bold #89b4fa")
        out.append(bullet, style="#e2e8f0")
        out.append("\n")

    if step.example:
        out.append("\n")
        out.append("Example\n", style="bold #f9e2af")
        out.append(f"  {step.example}\n", style="#f5e0dc")

    if step.references:
        out.append("\n")
        out.append("Sources\n", style="bold dim #a6e3a1")
        for ref in step.references:
            out.append("  ↗ ", style="bold #a6e3a1")
            if ref.source:
                out.append(f"[{ref.source}] ", style="bold #f9e2af")
            if ref.url:
                out.append(
                    ref.label,
                    style=Style(color="#89b4fa", underline=True, link=ref.url),
                )
            else:
                out.append(ref.label, style="#cdd6f4")
            out.append("\n")

    out.append("\n")
    out.append("─" * 34 + "\n", style="bright_black")
    out.append("Narration\n", style="bold dim cyan")
    out.append(f'"{step.narration}"', style="italic dim white")

    return out


class WalkthroughHeader(Static):
    """Top status bar displaying title, step progress, auto-play, and voice state."""

    def update_state(
        self,
        *,
        title: str,
        step_index: int,
        total_steps: int,
        voice_enabled: bool,
        has_voice_backend: bool,
        is_speaking: bool,
        auto_advance: bool,
    ) -> None:
        header = Text()
        header.append(" wthdic ", style="bold #11111b on #89dceb")
        header.append(f"  {title}  ", style="bold bright_white")

        # Progress text + visual pips
        header.append(f"Step {step_index + 1} / {total_steps} ", style="bold #f9e2af")
        pips = "".join("●" if i <= step_index else "○" for i in range(total_steps))
        header.append(f"{pips}  ", style="#89b4fa")

        if auto_advance:
            header.append("[AUTO: ON] ", style="bold #11111b on #a6e3a1")
        else:
            header.append("[PAUSED] ", style="dim white")

        if voice_enabled and has_voice_backend:
            if is_speaking:
                header.append("[Voice: ON ♪]", style="bold #11111b on #74c7ec")
            else:
                header.append("[Voice: ON]", style="bold #a6e3a1")
        elif voice_enabled and not has_voice_backend:
            header.append("[Voice: N/A]", style="bold yellow")
        else:
            header.append("[Muted]", style="bold #f38ba8")

        self.update(header)


class StepJumpModal(ModalScreen[int | None]):
    """Quick step-jump modal toggled via `g`."""

    BINDINGS = [
        Binding("escape", "dismiss_modal", "Close", show=False),
        Binding("g", "dismiss_modal", "Close", show=False),
        Binding("q", "dismiss_modal", "Close", show=False),
    ]

    DEFAULT_CSS = """
    StepJumpModal {
        align: center middle;
        background: rgba(10, 14, 24, 0.72);
    }

    #jump-dialog {
        width: 78;
        max-width: 92%;
        height: auto;
        max-height: 75%;
        background: #181825;
        border: heavy #89dceb;
        padding: 1 2;
    }

    #jump-title {
        text-style: bold;
        color: #89dceb;
        margin-bottom: 1;
    }

    #jump-options {
        height: auto;
        max-height: 18;
        background: #11111b;
        border: round #45475a;
    }

    #jump-hint {
        color: #9399b2;
        margin-top: 1;
    }
    """

    def __init__(self, walkthrough: Walkthrough, current_index: int) -> None:
        super().__init__()
        self._walkthrough = walkthrough
        self._current_index = current_index

    def compose(self) -> ComposeResult:
        nodes = self._walkthrough.diagram.node_map()
        options: list[Option] = []
        for idx, step in enumerate(self._walkthrough.steps):
            marker = "▶" if idx == self._current_index else " "
            node = nodes.get(step.active_node)
            node_name = node.label if node else step.active_node
            is_cur = idx == self._current_index
            label = Text()
            label.append(
                f"{marker} {idx + 1:02d}. ",
                style="bold cyan" if is_cur else "dim white",
            )
            label.append(
                step.title,
                style="bold bright_white" if is_cur else "white",
            )
            label.append(f"  [{node_name}]", style="cyan")
            label.append(f"  {step.file_path}", style="dim white")
            options.append(Option(label, id=str(idx)))

        with Vertical(id="jump-dialog"):
            yield Static("Jump to Walkthrough Step", id="jump-title")
            yield OptionList(*options, id="jump-options")
            yield Static("Enter: jump   ·   Esc / g: close", id="jump-hint")

    def on_mount(self) -> None:
        option_list = self.query_one("#jump-options", OptionList)
        option_list.highlighted = self._current_index
        option_list.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option_index)

    def action_dismiss_modal(self) -> None:
        self.dismiss(None)


class WalkthroughApp(App[None]):
    """Interactive terminal walkthrough player with pulsing flow diagram and TTS."""

    TITLE = "wthdic"

    BINDINGS = [
        Binding("n", "next_step", "Next", key_display="n/→"),
        Binding("right", "next_step", "Next", show=False),
        Binding("p", "prev_step", "Prev", key_display="p/←"),
        Binding("left", "prev_step", "Prev", show=False),
        Binding("space", "toggle_auto", "Play/Pause", key_display="Space"),
        Binding("m", "toggle_mute", "Mute", key_display="m"),
        Binding("r", "replay", "Replay", key_display="r"),
        Binding("g", "toggle_jump", "Steps", key_display="g"),
        Binding("q", "quit", "Quit", key_display="q"),
    ]

    CSS = """
    Screen {
        background: #11111b;
        color: #cdd6f4;
        layout: vertical;
    }

    #header-bar {
        dock: top;
        height: 1;
        background: #1e1e2e;
        color: #cdd6f4;
        padding: 0 1;
    }

    #diagram-pane {
        height: 28%;
        min-height: 7;
        border: round #45475a;
        border-title-color: #89dceb;
        border-title-style: bold;
        background: #181825;
        padding: 1 1 0 1;
    }

    #diagram-content {
        width: 100%;
        height: auto;
        content-align: center middle;
    }

    #bottom-split {
        height: 1fr;
        layout: horizontal;
    }

    #bottom-split.stacked {
        layout: vertical;
    }

    #diff-pane {
        width: 60%;
        height: 100%;
        border: round #45475a;
        border-title-color: #a6e3a1;
        border-title-style: bold;
        background: #14141f;
        padding: 0 1;
    }

    #explanation-pane {
        width: 40%;
        height: 100%;
        border: round #45475a;
        border-title-color: #f9e2af;
        border-title-style: bold;
        background: #181825;
        padding: 0 1;
    }

    #bottom-split.stacked #diff-pane {
        width: 100%;
        height: 55%;
    }

    #bottom-split.stacked #explanation-pane {
        width: 100%;
        height: 45%;
    }

    #diff-content, #explanation-content {
        width: 100%;
        height: auto;
    }

    Footer {
        background: #1e1e2e;
    }
    """

    def __init__(
        self,
        walkthrough: Walkthrough,
        *,
        no_voice: bool = False,
        auto_advance: bool = False,
        tts: TTSController | None = None,
        fallback_delay_seconds: float | None = None,
    ) -> None:
        super().__init__()
        self.walkthrough = walkthrough
        self.step_index: int = 0
        self.pulse_phase: int = 0
        self.auto_advance: bool = auto_advance
        self._fallback_delay_override = fallback_delay_seconds
        self._visited_nodes: set[str] = set()
        self._step_epoch: int = 0
        self._auto_timer: Timer | None = None
        self._pulse_timer: Timer | None = None
        self.tts: TTSController = (
            tts if tts is not None else TTSController(enabled=not no_voice)
        )

    @property
    def current_step(self) -> WalkthroughStep:
        return self.walkthrough.steps[self.step_index]

    def compose(self) -> ComposeResult:
        yield WalkthroughHeader(id="header-bar")
        with VerticalScroll(id="diagram-pane"):
            yield Static(id="diagram-content")
        with Container(id="bottom-split"):
            with VerticalScroll(id="diff-pane"):
                yield Static(id="diff-content")
            with VerticalScroll(id="explanation-pane"):
                yield Static(id="explanation-content")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#diagram-pane").border_title = "Architecture Flow"
        self.query_one("#explanation-pane").border_title = "What Changed & Why"
        self._apply_responsive_layout(self.size.width)
        self._pulse_timer = self.set_interval(0.35, self._tick_pulse)
        self._show_step(0, speak=True)

    def on_unmount(self) -> None:
        self._cancel_auto_timer()
        if self._pulse_timer is not None:
            self._pulse_timer.stop()
            self._pulse_timer = None
        self.tts.close()

    def on_resize(self, event: events.Resize) -> None:
        self._apply_responsive_layout(event.size.width)
        self._refresh_diagram()

    def _apply_responsive_layout(self, width: int) -> None:
        split = self.query_one("#bottom-split")
        if width < 92:
            split.add_class("stacked")
        else:
            split.remove_class("stacked")

    def _tick_pulse(self) -> None:
        self.pulse_phase = (self.pulse_phase + 1) % 4
        self._refresh_diagram()
        self._refresh_header()

    def _refresh_header(self) -> None:
        header = self.query_one("#header-bar", WalkthroughHeader)
        header.update_state(
            title=self.walkthrough.title,
            step_index=self.step_index,
            total_steps=len(self.walkthrough.steps),
            voice_enabled=self.tts.enabled,
            has_voice_backend=self.tts.has_backend,
            is_speaking=self.tts.is_speaking,
            auto_advance=self.auto_advance,
        )

    def _refresh_diagram(self) -> None:
        pane = self.query_one("#diagram-pane")
        content = self.query_one("#diagram-content", Static)
        raw_w = pane.size.width if pane.size.width > 0 else self.size.width
        avail_width = max(30, raw_w - 4)
        rendered = render_diagram(
            self.walkthrough.diagram,
            active_node=self.current_step.active_node,
            pulse_phase=self.pulse_phase,
            width=avail_width,
            visited_nodes=self._visited_nodes,
        )
        content.update(rendered)

    def _cancel_auto_timer(self) -> None:
        if self._auto_timer is not None:
            self._auto_timer.stop()
            self._auto_timer = None

    def _fallback_reading_seconds(self, step: WalkthroughStep) -> float:
        if self._fallback_delay_override is not None:
            return self._fallback_delay_override
        words = len(step.narration.split())
        return max(4.0, min(12.0, words / 3.0))

    def _schedule_fallback_advance(self, epoch: int) -> None:
        self._cancel_auto_timer()
        if not self.auto_advance or self.step_index >= len(self.walkthrough.steps) - 1:
            return
        delay = self._fallback_reading_seconds(self.current_step)
        self._auto_timer = self.set_timer(delay, lambda: self._advance_if_epoch(epoch))

    def _advance_if_epoch(self, epoch: int) -> None:
        if epoch != self._step_epoch or not self.auto_advance:
            return
        if self.step_index < len(self.walkthrough.steps) - 1:
            self._show_step(self.step_index + 1, speak=True)
        else:
            self.auto_advance = False
            self._refresh_header()

    def _on_tts_complete_from_thread(self, epoch: int, completed_normally: bool) -> None:
        with contextlib.suppress(RuntimeError):
            self.call_from_thread(self._handle_tts_complete, epoch, completed_normally)

    def _handle_tts_complete(self, epoch: int, completed_normally: bool) -> None:
        self._refresh_header()
        if epoch != self._step_epoch or not self.auto_advance:
            return
        if self.step_index >= len(self.walkthrough.steps) - 1:
            self.auto_advance = False
            self._refresh_header()
            return
        if completed_normally:
            self._cancel_auto_timer()
            self._auto_timer = self.set_timer(0.65, lambda: self._advance_if_epoch(epoch))
        else:
            # Speech backend failed mid-step — fall back to silent reading timer.
            self._schedule_fallback_advance(epoch)

    def _start_narration(self, epoch: int) -> None:
        step = self.current_step
        started = self.tts.speak(
            step.narration,
            on_complete=lambda ok: self._on_tts_complete_from_thread(epoch, ok),
        )
        self._refresh_header()
        if not started and self.auto_advance:
            self._schedule_fallback_advance(epoch)

    def _show_step(self, index: int, *, speak: bool) -> None:
        clamped = max(0, min(len(self.walkthrough.steps) - 1, index))
        self._cancel_auto_timer()
        self.tts.stop()

        self._step_epoch += 1
        epoch = self._step_epoch
        self.step_index = clamped
        step = self.current_step
        self._visited_nodes.add(step.active_node)

        # Update diff viewer
        diff_pane = self.query_one("#diff-pane", VerticalScroll)
        diff_pane.border_title = f"Diff · {step.file_path}"
        self.query_one("#diff-content", Static).update(format_diff_hunk(step.diff_hunk))
        diff_pane.scroll_home(animate=False)

        # Update explanation panel
        nodes = self.walkthrough.diagram.node_map()
        node = nodes.get(step.active_node)
        node_label = node.label if node else step.active_node
        file_hint = node.file_hint if node else step.file_path
        expl_pane = self.query_one("#explanation-pane", VerticalScroll)
        self.query_one("#explanation-content", Static).update(
            format_explanation(step, node_label, file_hint)
        )
        expl_pane.scroll_home(animate=False)

        self._refresh_diagram()
        self._refresh_header()

        if speak:
            self._start_narration(epoch)

    def action_next_step(self) -> None:
        if self.step_index < len(self.walkthrough.steps) - 1:
            self._show_step(self.step_index + 1, speak=True)
        else:
            self.notify("Already on the final step.", timeout=1.5)

    def action_prev_step(self) -> None:
        if self.step_index > 0:
            self._show_step(self.step_index - 1, speak=True)
        else:
            self.notify("Already on the first step.", timeout=1.5)

    def action_toggle_auto(self) -> None:
        self.auto_advance = not self.auto_advance
        if not self.auto_advance:
            self._cancel_auto_timer()
        else:
            if self.step_index >= len(self.walkthrough.steps) - 1:
                self.auto_advance = False
                self.notify("At the final step — press 'p' or 'g' to jump back.", timeout=2.0)
            elif not self.tts.is_speaking:
                self._schedule_fallback_advance(self._step_epoch)
        self._refresh_header()

    def action_toggle_mute(self) -> None:
        enabled = self.tts.toggle_mute()
        if not enabled:
            # Voice muted: immediately stopped by controller; switch auto-advance to fallback timer.
            if self.auto_advance:
                self._schedule_fallback_advance(self._step_epoch)
        else:
            # Voice unmuted: cancel fallback timer and narrate the current step.
            self._cancel_auto_timer()
            self._step_epoch += 1
            self._start_narration(self._step_epoch)
        self._refresh_header()

    def action_replay(self) -> None:
        if not self.tts.enabled:
            self.notify("Voice is muted — press 'm' to unmute.", timeout=2.0)
            return
        if not self.tts.has_backend:
            self.notify("No text-to-speech engine is available on this system.", timeout=2.0)
            return
        self._cancel_auto_timer()
        self._step_epoch += 1
        self._start_narration(self._step_epoch)

    def action_toggle_jump(self) -> None:
        if isinstance(self.screen, StepJumpModal):
            self.screen.dismiss(None)
            return

        def _on_selected(selected: int | None) -> None:
            if selected is not None and selected != self.step_index:
                self._show_step(selected, speak=True)

        self.push_screen(StepJumpModal(self.walkthrough, self.step_index), _on_selected)

    async def action_quit(self) -> None:
        self._cancel_auto_timer()
        self.tts.close()
        self.exit()
