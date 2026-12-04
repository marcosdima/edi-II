"""Reusable click-to-copy command bar widget for the TUI log console."""

import importlib.util
import os
import shutil
import subprocess
import sys

from rich.markup import escape
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.css.query import NoMatches
from textual.timer import Timer
from textual.widgets import Input, Label

from .theme import COLOR_INFO, COLOR_MUTED, COLOR_PRIMARY, COLOR_SUCCESS, COLOR_WARNING

_TK_CLIPBOARD_PROC: subprocess.Popen[bytes] | None = None

_TK_CLIPBOARD_SCRIPT = """
import sys, tkinter as tk
text = sys.stdin.read()
root = tk.Tk()
root.withdraw()
root.clipboard_clear()
root.clipboard_append(text)
root.update()
def _poll():
    try:
        if root.clipboard_get() != text:
            root.destroy()
            return
    except tk.TclError:
        root.destroy()
        return
    root.after(2000, _poll)
root.after(2000, _poll)
root.after(300000, root.destroy)
root.mainloop()
""".strip()


def copy_text_to_system_clipboard(text: str) -> bool:
    """Non-blocking best-effort copy to OS clipboard (Wayland/X11/macOS/Tkinter fallback).

    Uses DEVNULL for stdout/stderr so background clipboard daemons like xclip
    never block waiting on open pipe descriptors.
    """
    global _TK_CLIPBOARD_PROC

    candidates: list[list[str]] = []
    if os.environ.get("WAYLAND_DISPLAY"):
        candidates.append(["wl-copy"])
    candidates.extend(
        [
            ["xclip", "-selection", "clipboard"],
            ["xsel", "--clipboard", "--input"],
            ["pbcopy"],
        ]
    )
    if not os.environ.get("WAYLAND_DISPLAY"):
        candidates.append(["wl-copy"])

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

    has_display = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    if has_display and importlib.util.find_spec("tkinter") is not None:
        if _TK_CLIPBOARD_PROC is not None and _TK_CLIPBOARD_PROC.poll() is None:
            try:
                _TK_CLIPBOARD_PROC.terminate()
            except OSError:
                pass
        try:
            tk_proc = subprocess.Popen(
                [sys.executable, "-c", _TK_CLIPBOARD_SCRIPT],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            if tk_proc.stdin is not None:
                tk_proc.stdin.write(text.encode("utf-8"))
                tk_proc.stdin.close()
            _TK_CLIPBOARD_PROC = tk_proc
            return True
        except OSError:
            return False

    return False


class CopyCommandBar(Horizontal):
    """Clickable bar pinned below the log pane that copies a manual test command on click."""

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id, classes="copy-cmd-bar")
        self.command: str = ""
        self._copied_timer: Timer | None = None

    def compose(self) -> ComposeResult:
        yield Label("", classes="copy-cmd-text")
        yield Label(f"[bold {COLOR_INFO}]\\[ Copiar • Ctrl+Y ][/]", classes="copy-cmd-btn")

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
        label_prefix = "URL" if self.command.startswith(("http://", "https://")) else "CMD"
        self.query_one(".copy-cmd-text", Label).update(
            f"[bold {COLOR_INFO}]{label_prefix}[/]  [{COLOR_PRIMARY}]{escape(self.command)}[/]"
        )
        self.query_one(".copy-cmd-btn", Label).update(
            f"[bold {COLOR_INFO}]\\[ Copiar • Ctrl+Y ][/]"
        )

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
        sys_ok = copy_text_to_system_clipboard(self.command)
        self.add_class("copied")
        btn = self.query_one(".copy-cmd-btn", Label)
        if sys_ok:
            btn.update(f"[bold {COLOR_SUCCESS}]✓ Copiado[/]")
        else:
            btn.update(f"[bold {COLOR_WARNING}]✓ Copiado (terminal)[/]")
        self._stop_copied_timer()
        self._copied_timer = self.set_timer(2.0, self._reset_btn_label)
        return True

    def _reset_btn_label(self) -> None:
        self._copied_timer = None
        if not self.is_mounted:
            return
        self.remove_class("copied")
        if self.command:
            self.query_one(".copy-cmd-btn", Label).update(
                f"[bold {COLOR_MUTED}]\\[ Copiar • Ctrl+Y ][/]"
            )

    def on_click(self) -> None:
        """Copy the command on click and restore focus to the screen input."""
        self.copy_now()
        try:
            self.screen.query_one(Input).focus()
        except NoMatches:
            pass
