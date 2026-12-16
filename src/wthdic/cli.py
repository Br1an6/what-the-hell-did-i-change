"""Typer CLI entrypoint for `wthdic`."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError
from rich.console import Console

from wthdic import __version__
from wthdic.app import WalkthroughApp
from wthdic.demo_data import get_demo_walkthrough
from wthdic.models import Walkthrough

DEFAULT_WALKTHROUGH_PATH = (
    "/tmp/wthdic_walkthrough.json"
    if os.name == "posix"
    else str(Path(tempfile.gettempdir()) / "wthdic_walkthrough.json")
)

app = typer.Typer(
    name="wthdic",
    help="What The Hell Did I Change? Animated, narrated terminal walkthroughs for git diffs.",
    no_args_is_help=True,
    add_completion=False,
)

err_console = Console(stderr=True)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"wthdic {__version__}")
        raise typer.Exit()


@app.callback()
def _root_callback(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="Show the wthdic version and exit.",
        ),
    ] = False,
) -> None:
    """Root CLI callback."""


def _reattach_tty_stdin() -> None:
    """Reopen /dev/tty on fd 0 after reading JSON from piped stdin so Textual can read keys."""
    if sys.stdin.isatty():
        return
    if os.name != "posix":
        return
    try:
        tty_fd = os.open("/dev/tty", os.O_RDONLY)
        os.dup2(tty_fd, 0)
        os.close(tty_fd)
        sys.stdin = open(0, encoding="utf-8", closefd=False)  # noqa: SIM115
    except OSError:
        # Running in a non-interactive environment (e.g., CI); let Textual handle it.
        pass


def _load_walkthrough(source: str, *, reattach_tty: bool = True) -> Walkthrough:
    if source == "-":
        raw = sys.stdin.read()
        if reattach_tty:
            _reattach_tty_stdin()
        if not raw.strip():
            err_console.print(
                "[bold red]Error:[/bold red] Stdin was empty; expected walkthrough JSON."
            )
            raise typer.Exit(code=1)
        return Walkthrough.from_json_text(raw)

    path = Path(source).expanduser()
    if not path.exists():
        err_console.print(f"[bold red]Error:[/bold red] File not found: {path}")
        raise typer.Exit(code=1)
    if path.is_dir():
        err_console.print(
            f"[bold red]Error:[/bold red] Expected a JSON file, got directory: {path}"
        )
        raise typer.Exit(code=1)

    return Walkthrough.from_json_file(path)


def _load_or_exit(source: str, *, reattach_tty: bool = True) -> Walkthrough:
    try:
        return _load_walkthrough(source, reattach_tty=reattach_tty)
    except ValidationError as exc:
        err_console.print("[bold red]Invalid walkthrough JSON:[/bold red]")
        for err in exc.errors():
            loc = " -> ".join(str(part) for part in err["loc"])
            err_console.print(f"  [yellow]{loc}[/yellow]: {err['msg']}")
        raise typer.Exit(code=2) from exc
    except OSError as exc:
        err_console.print(f"[bold red]Error reading walkthrough:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command()
def play(
    path: Annotated[
        str,
        typer.Argument(
            help=(
                "Path to a walkthrough JSON file, or '-' for stdin "
                f"(defaults to {DEFAULT_WALKTHROUGH_PATH})."
            ),
        ),
    ] = DEFAULT_WALKTHROUGH_PATH,
    no_voice: Annotated[
        bool,
        typer.Option(
            "--no-voice",
            help="Disable voice narration (silent mode).",
        ),
    ] = False,
    auto: Annotated[
        bool,
        typer.Option(
            "--auto",
            help="Start with auto-advance enabled.",
        ),
    ] = False,
) -> None:
    """Launch the interactive TUI walkthrough from a JSON file or stdin."""
    walkthrough = _load_or_exit(path, reattach_tty=True)
    tui = WalkthroughApp(walkthrough, no_voice=no_voice, auto_advance=auto)
    tui.run()


@app.command()
def validate(
    path: Annotated[
        str,
        typer.Argument(
            help=(
                "Path to a walkthrough JSON file, or '-' for stdin "
                f"(defaults to {DEFAULT_WALKTHROUGH_PATH})."
            ),
        ),
    ] = DEFAULT_WALKTHROUGH_PATH,
) -> None:
    """Validate a walkthrough JSON file without launching the TUI."""
    walkthrough = _load_or_exit(path, reattach_tty=False)
    typer.echo(
        f"Valid walkthrough: {walkthrough.title!r} "
        f"({len(walkthrough.diagram.nodes)} nodes, {len(walkthrough.steps)} steps)"
    )


@app.command()
def demo(
    no_voice: Annotated[
        bool,
        typer.Option(
            "--no-voice",
            help="Disable voice narration (silent mode).",
        ),
    ] = False,
    auto: Annotated[
        bool,
        typer.Option(
            "--auto",
            help="Start with auto-advance enabled.",
        ),
    ] = False,
) -> None:
    """Launch an immediate built-in sample walkthrough (API rate limiting)."""
    walkthrough = get_demo_walkthrough()
    tui = WalkthroughApp(walkthrough, no_voice=no_voice, auto_advance=auto)
    tui.run()


@app.command()
def schema() -> None:
    """Print the expected walkthrough JSON Schema to stdout."""
    typer.echo(json.dumps(Walkthrough.json_schema_dict(), indent=2))
