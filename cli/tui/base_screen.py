"""Shared base screen providing common layout composition, command selector, and HTTP helpers."""

from dataclasses import dataclass
from typing import Any

import requests
from textual import events
from textual.containers import Horizontal, Vertical
from textual.geometry import Size
from textual.screen import Screen
from textual.widgets import Input, Label, OptionList, RichLog, Static
from textual.widgets.option_list import Option

from ..client import ProxyClient
from ..config import ProxyConfig, get_proxy_config
from .theme import (
    COLOR_DIM,
    COLOR_MUTED,
    COLOR_PRIMARY,
    apply_responsive_classes,
    format_command_help,
)
from .toast import ExpandableToast


@dataclass(frozen=True)
class CommandSpec:
    """Declarative specification for a TUI slash/text command."""

    name: str
    description: str
    aliases: tuple[str, ...] = ()
    args: str = ""

    @property
    def usage(self) -> str:
        return f"{self.name} {self.args}".strip()


class BaseTUIScreen(Screen[None]):
    """Base Textual screen with unified layout composition, slash-command selector, and HTTP helpers."""

    SCREEN_COMMANDS: list[CommandSpec] = []

    def __init__(self, config: ProxyConfig | None = None) -> None:
        super().__init__()
        self.config = config or get_proxy_config()
        self.client = ProxyClient(self.config)
        self._input_widget_id = "input"
        self._status_widget_id = "status_bar"
        self._default_status_text = ""
        self._compact_status_text = ""
        self._input_history: list[str] = []
        self._history_index: int | None = None
        self._history_draft = ""
        self._suppress_palette_once = False

    def on_mount(self) -> None:
        """Apply initial responsive layout classes."""
        self._sync_responsive_layout()

    def on_resize(self, event: events.Resize) -> None:
        """Update responsive layout classes and hooks when terminal dimensions change."""
        self._sync_responsive_layout(event.size)

    def _active_default_status(self, width: int | None = None) -> str:
        w = width if width is not None else self.size.width
        if self._compact_status_text and w and (w < 96 or w < len(self._default_status_text) + 2):
            return self._compact_status_text
        return self._default_status_text

    def _sync_responsive_layout(self, size: Size | None = None) -> None:
        w, h = apply_responsive_classes(self, size)
        if self._default_status_text:
            target = self._active_default_status(w)
            try:
                status_lbl = self.query_one(f"#{self._status_widget_id}", Label)
                current = str(status_lbl.content)
                if current in (self._default_status_text, self._compact_status_text):
                    status_lbl.update(target)
            except Exception:
                pass
        self.on_responsive_resize(w, h)

    def on_responsive_resize(self, width: int, height: int) -> None:
        """Hook for subclasses to adapt dynamic content on viewport resize."""

    @staticmethod
    def sync_dashboard_hero(
        screen: Screen[Any],
        *,
        title: str,
        full_subtitle: str,
        compact_subtitle: str,
        esc_label: str,
        width: int,
        height: int,
    ) -> None:
        """Update a dashboard `.main-hero` widget between 2-line spacious and 1-line compact."""
        try:
            hero = screen.query_one(".main-hero", Static)
        except Exception:
            return
        if width < 76:
            hero.update(
                f"[bold {COLOR_PRIMARY}]{title}[/]  [dim {COLOR_MUTED}]•  \\[Esc] {esc_label}[/]"
            )
        elif width < 108 or height < 35:
            hero.update(
                f"[bold {COLOR_PRIMARY}]{title}[/]  "
                f"[dim {COLOR_MUTED}]•  {compact_subtitle}  •  \\[Esc] {esc_label}[/]"
            )
        else:
            hero.update(f"[bold {COLOR_PRIMARY}]{title}[/]\n[dim {COLOR_MUTED}]{full_subtitle}[/]")

    def record_input_history(self, text: str) -> None:
        """Store submitted input in history and reset navigation cursor."""
        cleaned = text.strip()
        if cleaned and (not self._input_history or self._input_history[-1] != cleaned):
            self._input_history.append(cleaned)
        self._history_index = None
        self._history_draft = ""

    def get_commands(self) -> list[CommandSpec]:
        """Return available commands for this screen."""
        return list(self.SCREEN_COMMANDS)

    def compose_header(
        self,
        title: str,
        meta: str,
        *,
        title_id: str | None = None,
        meta_id: str | None = None,
    ) -> Horizontal:
        """Build the standard top monochrome header bar."""
        return Horizontal(
            Label(title, classes="tui-header-title", id=title_id),
            Label(meta, classes="tui-header-meta", id=meta_id),
            classes="tui-header",
        )

    def compose_log_body(self, log_id: str) -> Vertical:
        """Build the standard scrollable RichLog content area with line wrapping."""
        return Vertical(
            RichLog(
                classes="tui-log",
                id=log_id,
                wrap=True,
                min_width=20,
                highlight=False,
                markup=True,
                auto_scroll=True,
            ),
            classes="tui-content",
        )

    def compose_bottom_panel(
        self,
        placeholder: str,
        status_text: str,
        *,
        input_id: str,
        status_id: str,
        compact_status_text: str | None = None,
    ) -> Vertical:
        """Build the bottom dock with slash-command selector popup + input panel."""
        self._input_widget_id = input_id
        self._status_widget_id = status_id
        self._default_status_text = status_text
        self._compact_status_text = compact_status_text or status_text
        initial_status = self._active_default_status()
        return Vertical(
            OptionList(id="command_palette"),
            Vertical(
                Horizontal(
                    Vertical(
                        Input(placeholder=placeholder, classes="tui-input", id=input_id),
                        classes="tui-input-wrapper",
                    ),
                    classes="tui-input-row",
                ),
                Label(initial_status, classes="tui-status-bar", id=status_id, markup=False),
                classes="tui-bottom-panel",
            ),
            classes="tui-bottom-dock",
        )

    def _update_status_bar(self, text: str) -> None:
        try:
            self.query_one(f"#{self._status_widget_id}", Label).update(text)
        except Exception:
            pass

    def _hide_command_palette(self) -> None:
        try:
            palette = self.query_one("#command_palette", OptionList)
            palette.display = False
        except Exception:
            pass

    def on_input_changed(self, event: Input.Changed) -> None:
        """Show live slash-command selector when typing '/'."""
        if self._suppress_palette_once:
            self._suppress_palette_once = False
            return
        raw = event.value.lstrip()
        if not raw.startswith("/"):
            self._hide_command_palette()
            self._update_status_bar(self._active_default_status())
            return

        commands = self.get_commands()
        if not commands:
            return

        prefix = raw.split()[0].lower()
        matches = [
            c
            for c in commands
            if c.name.lower().startswith(prefix)
            or any(f"/{a.lstrip('/')}".startswith(prefix) for a in c.aliases)
        ]

        try:
            palette = self.query_one("#command_palette", OptionList)
        except Exception:
            return

        palette.clear_options()
        if not matches:
            palette.display = False
            self._update_status_bar(" Sin coincidencias. Escribí /help para ver los comandos.")
            return

        usage_width = 16 if (self.size.width and self.size.width < 76) else 22
        for cmd in matches:
            label = (
                f"[bold {COLOR_PRIMARY}]{cmd.usage:<{usage_width}}[/]  "
                f"[dim {COLOR_DIM}]{cmd.description}[/]"
            )
            palette.add_option(Option(label, id=cmd.name))

        palette.display = True
        palette.highlighted = 0
        self._update_status_bar(
            " [↑/↓] Navegar  •  [Tab] Autocompletar  •  [Enter / Click] Ejecutar  •  [Esc] Cerrar"
        )

    async def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        """Fill or execute the selected slash command from the command selector."""
        if event.option_list.id != "command_palette":
            return

        cmd_name = event.option_id
        cmd_spec = next((c for c in self.get_commands() if c.name == cmd_name), None)
        self._hide_command_palette()
        self._update_status_bar(self._active_default_status())

        inp = self.query_one(f"#{self._input_widget_id}", Input)
        inp.focus()
        if not cmd_spec:
            return

        if cmd_spec.args:
            self._suppress_palette_once = True
            inp.value = f"{cmd_spec.name} "
            inp.cursor_position = len(inp.value)
        else:
            self._suppress_palette_once = True
            inp.value = cmd_spec.name
            await inp.action_submit()

    def on_key(self, event: events.Key) -> None:
        """Handle slash-command palette navigation and Up/Down input history."""
        try:
            palette = self.query_one("#command_palette", OptionList)
        except Exception:
            palette = None

        if palette is not None and palette.display:
            if event.key == "down" and not palette.has_focus:
                palette.focus()
                event.stop()
            elif event.key == "tab":
                idx = palette.highlighted if palette.highlighted is not None else 0
                if 0 <= idx < palette.option_count:
                    opt = palette.get_option_at_index(idx)
                    cmd_spec = next((c for c in self.get_commands() if c.name == opt.id), None)
                    self._hide_command_palette()
                    self._update_status_bar(self._active_default_status())
                    inp = self.query_one(f"#{self._input_widget_id}", Input)
                    inp.focus()
                    if cmd_spec:
                        self._suppress_palette_once = True
                        inp.value = f"{cmd_spec.name} " if cmd_spec.args else cmd_spec.name
                        inp.cursor_position = len(inp.value)
                event.prevent_default()
                event.stop()
            elif event.key == "escape":
                self._hide_command_palette()
                self._update_status_bar(self._active_default_status())
                self.query_one(f"#{self._input_widget_id}", Input).focus()
                event.stop()
            return

        try:
            inp = self.query_one(f"#{self._input_widget_id}", Input)
        except Exception:
            return

        if not inp.has_focus or not self._input_history:
            return

        if event.key == "up":
            if self._history_index is None:
                self._history_draft = inp.value
                self._history_index = len(self._input_history) - 1
            elif self._history_index > 0:
                self._history_index -= 1
            inp.value = self._input_history[self._history_index]
            inp.cursor_position = len(inp.value)
            event.stop()
        elif event.key == "down" and self._history_index is not None:
            if self._history_index < len(self._input_history) - 1:
                self._history_index += 1
                inp.value = self._input_history[self._history_index]
            else:
                self._history_index = None
                inp.value = self._history_draft
            inp.cursor_position = len(inp.value)
            event.stop()

    def show_help(self, header: str = "Comandos disponibles:") -> None:
        """Write the screen's registered commands to its RichLog."""
        log = self.query_one(RichLog)
        rows = [(c.usage, c.description) for c in self.get_commands()]
        for line in format_command_help(header, rows):
            log.write(line)

    def handle_common_command(self, raw_text: str) -> bool:
        """Handle universal commands (/help, /clear, /back, /exit, /quit). Returns True if handled."""
        self._hide_command_palette()
        cmd = raw_text.strip().split()[0].lower()
        if cmd in ("/help", "help", "?"):
            self.show_help()
            return True
        if cmd in ("/clear", "clear", "cls"):
            clear_action = getattr(self, "action_clear_log", None)
            if callable(clear_action):
                clear_action()
            else:
                self.query_one(RichLog).clear()
            return True
        if cmd in ("/back", "/exit", "/quit"):
            if len(self.app.screen_stack) > 1:
                self.app.pop_screen()
            else:
                self.app.exit()
            return True
        return False

    def api_get(self, endpoint: str, timeout: int = 8) -> requests.Response | None:
        """Send a GET request to the reverse proxy."""
        return self.client.get(endpoint, timeout=timeout)

    def api_post(
        self, endpoint: str, data: dict[str, Any], timeout: int = 15
    ) -> requests.Response | None:
        """Send a POST request with JSON payload to the reverse proxy."""
        return self.client.post(endpoint, data, timeout=timeout)

    def show_toast(
        self,
        title: str,
        body: str,
        *,
        kind: str = "error",
        max_toasts: int = 3,
    ) -> ExpandableToast:
        """Display an expandable toast notification floating above the screen."""
        try:
            layer = self.query_one("#toast_layer", Vertical)
        except Exception:
            layer = Vertical(id="toast_layer")
            self.mount(layer)

        existing = list(layer.query(ExpandableToast))
        while len(existing) >= max_toasts:
            existing.pop(0).remove()

        toast = ExpandableToast(title=title, body=body, kind=kind)
        layer.display = True
        layer.mount(toast)
        return toast
