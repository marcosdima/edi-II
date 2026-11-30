"""Subtle animated step-progress loader bar for smooth test transitions."""

from rich.markup import escape
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.timer import Timer
from textual.widgets import Label

from .theme import (
    COLOR_DIM,
    COLOR_ERROR,
    COLOR_INFO,
    COLOR_MUTED,
    COLOR_PRIMARY,
    COLOR_SUBTLE,
    COLOR_SUCCESS,
)

_SPINNER_FRAMES: tuple[str, ...] = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")


def format_step_dots(
    current: int,
    total: int,
    results: dict[int, bool] | None = None,
) -> str:
    """Render compact progress dots reflecting per-step pass/fail/running/pending state."""
    step_results = results or {}
    parts: list[str] = []
    for i in range(1, total + 1):
        if i in step_results:
            color = COLOR_SUCCESS if step_results[i] else COLOR_ERROR
            parts.append(f"[bold {color}]●[/]")
        elif i == current:
            parts.append(f"[bold {COLOR_INFO}]●[/]")
        elif i < current:
            parts.append(f"[bold {COLOR_SUCCESS}]●[/]")
        else:
            parts.append(f"[dim {COLOR_SUBTLE}]○[/]")
    return " ".join(parts)


class TestStepLoader(Horizontal):
    """Compact 1-line animated bar showing spinner, step dots, and active test title."""

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id, classes="step-loader-bar")
        self._frame_idx = 0
        self._current = 0
        self._total = 0
        self._label = ""
        self._step_results: dict[int, bool] = {}
        self._timer: Timer | None = None

    def compose(self) -> ComposeResult:
        yield Label("", classes="step-loader-left")
        yield Label("", classes="step-loader-dots")

    def start_step(self, current: int, total: int, name: str) -> None:
        """Show the loader and begin animating for the given test step."""
        if not self.is_mounted:
            return
        if current == 1:
            self._step_results.clear()
        self._current = current
        self._total = total
        self._label = name
        self._frame_idx = 0
        self.display = True
        self.remove_class("step-ok", "step-err")
        self._render_frame()
        self._stop_timer()
        self._timer = self.set_interval(0.08, self._advance_frame)

    def finish_step(self, passed: bool) -> None:
        """Stop spinning and show the completed status for the current step."""
        self._stop_timer()
        if not self.is_mounted:
            return
        self._step_results[self._current] = passed
        icon = "✓" if passed else "✗"
        color = COLOR_SUCCESS if passed else COLOR_ERROR
        self.remove_class("step-ok", "step-err")
        self.add_class("step-ok" if passed else "step-err")
        self.query_one(".step-loader-left", Label).update(
            f"[bold {color}]{icon}[/]  "
            f"[bold {COLOR_PRIMARY}]Paso {self._current}/{self._total}[/]  "
            f"[dim {COLOR_MUTED}]•[/]  [{color}]{escape(self._label)}[/]"
        )
        dots = format_step_dots(self._current, self._total, self._step_results)
        self.query_one(".step-loader-dots", Label).update(dots)

    def hide_loader(self) -> None:
        """Stop any running animation and hide the loader bar."""
        self._stop_timer()
        self._step_results.clear()
        self.display = False
        self.remove_class("step-ok", "step-err")

    def on_unmount(self) -> None:
        self._stop_timer()

    def _stop_timer(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None

    def _advance_frame(self) -> None:
        if not self.is_mounted:
            self._stop_timer()
            return
        self._frame_idx = (self._frame_idx + 1) % len(_SPINNER_FRAMES)
        self._render_frame()

    def _render_frame(self) -> None:
        if not self.is_mounted:
            return
        spinner = _SPINNER_FRAMES[self._frame_idx]
        self.query_one(".step-loader-left", Label).update(
            f"[bold {COLOR_INFO}]{spinner}[/]  "
            f"[bold {COLOR_PRIMARY}]Ejecutando {self._current}/{self._total}[/]  "
            f"[dim {COLOR_DIM}]•[/]  [{COLOR_MUTED}]{escape(self._label)}...[/]"
        )
        self.query_one(".step-loader-dots", Label).update(
            format_step_dots(self._current, self._total, self._step_results)
        )
