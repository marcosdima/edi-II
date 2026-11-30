"""Reusable click-to-copy command bar widget for the TUI log console."""

import shutil
import subprocess

from rich.markup import escape
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.css.query import NoMatches
from textual.timer import Timer
from textual.widgets import Input, Label

from .theme import COLOR_INFO, COLOR_MUTED, COLOR_PRIMARY, COLOR_SUCCESS


def copy_text_to_system_clipboard(text: str) -> bool:
    """Non-blocking best-effort copy to OS clipboard (Wayland/X11/macOS).

    Uses DEVNULL for stdout/stderr so background clipboard daemons like xclip
    never block waiting on open pipe descriptors.
    """
    candidates: list[list[str]] = [
        ["wl-copy"],
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
        ["pbcopy"],
    ]
    for cmd in candidates:
        if shutil.which(cmd[0]):
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if proc.stdin is not None:
                    proc.stdin.write(text.encode("utf-8"))
                    proc.stdin.close()
                return True
            except OSError:
                continue
    return False


class CopyCommandBar(Horizontal):
    """Clickable bar pinned below the log pane that copies a manual test command on click."""

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id, classes="copy-cmd-bar")
        self.command: str = ""
        self._copied_timer: Timer | None = None

    def compose(self) -> ComposeResult:
        yield Label("", classes="copy-cmd-text")
        yield Label("[ Copiar ]", classes="copy-cmd-btn")

    def _stop_copied_timer(self) -> None:
        if self._copied_timer is not None:
            self._copied_timer.stop()
            self._copied_timer = None

    def set_command(self, command: str) -> None:
        """Show the bar with a new copyable command."""
        self._stop_copied_timer()
        self.command = command.strip()
        if not self.command:
            self.clear_command()
            return
        if not self.is_mounted:
            return
        self.display = True
        self.remove_class("copied")
        self.query_one(".copy-cmd-text", Label).update(
            f"[bold {COLOR_INFO}]CMD[/]  [{COLOR_PRIMARY}]{escape(self.command)}[/]"
        )
        self.query_one(".copy-cmd-btn", Label).update(f"[bold {COLOR_INFO}][ Copiar ][/]")

    def clear_command(self) -> None:
        """Hide and reset the copy bar."""
        self._stop_copied_timer()
        self.command = ""
        self.display = False
        self.remove_class("copied")

    def on_unmount(self) -> None:
        self._stop_copied_timer()

    def copy_now(self) -> bool:
        """Copy the active command to clipboard and display brief visual feedback."""
        if not self.command or not self.is_mounted:
            return False
        self.app.copy_to_clipboard(self.command)
        copy_text_to_system_clipboard(self.command)
        self.add_class("copied")
        self.query_one(".copy-cmd-btn", Label).update(f"[bold {COLOR_SUCCESS}]✓ Copiado[/]")
        self._stop_copied_timer()
        self._copied_timer = self.set_timer(2.0, self._reset_btn_label)
        return True

    def _reset_btn_label(self) -> None:
        self._copied_timer = None
        if not self.is_mounted:
            return
        self.remove_class("copied")
        if self.command:
            self.query_one(".copy-cmd-btn", Label).update(f"[bold {COLOR_MUTED}][ Copiar ][/]")

    def on_click(self) -> None:
        """Copy the command on click and restore focus to the screen input."""
        self.copy_now()
        try:
            self.screen.query_one(Input).focus()
        except NoMatches:
            pass
