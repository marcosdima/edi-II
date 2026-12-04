import re
from typing import Any

import requests
from rich.markup import escape
from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Grid, Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, RichLog, Static

from ..client import ProxyClient
from ..config import (
    ProxyConfig,
    get_proxy_config,
    is_reserved_chat_username,
    parse_new_conversation_args,
)
from .base_screen import BaseTUIScreen, CommandSpec
from .chat_screen import ChatScreen
from .theme import (
    COLOR_DIM,
    COLOR_FOREGROUND,
    COLOR_MUTED,
    COLOR_PRIMARY,
    COLOR_RULE,
    apply_responsive_classes,
    format_dot_matrix,
    format_message_preview,
    format_status_err,
    format_system_event,
)


class UserChip(Static):
    """Clickable rectangular chip representing a user in the conversation creator."""

    def __init__(
        self,
        username: str,
        *,
        selected: bool = False,
        locked: bool = False,
        id: str | None = None,
    ) -> None:
        self.username = username
        self.selected = selected or locked
        self.locked = locked
        classes = (
            "user-chip locked" if locked else ("user-chip selected" if selected else "user-chip")
        )
        super().__init__(self._render_label(), classes=classes, id=id)

    def _render_label(self) -> str:
        if self.locked:
            return f"● Yo ({escape(self.username)})"
        prefix = "✓" if self.selected else "+"
        return f"{prefix} {escape(self.username)}"

    def on_click(self) -> None:
        if self.locked:
            return
        self.selected = not self.selected
        self.set_class(self.selected, "selected")
        self.update(self._render_label())


class NewConversationModal(ModalScreen[tuple[str, list[str]] | None]):
    """Minimalist modal dialog to create a new chat conversation with user chips."""

    BINDINGS = [Binding("escape", "cancel", "Cancel", show=False)]

    def __init__(self, current_user: str, config: ProxyConfig | None = None) -> None:
        super().__init__()
        self.current_user = current_user
        self.config = config or get_proxy_config()
        self.client = ProxyClient(self.config)

    def api_get(self, endpoint: str, timeout: int = 8) -> requests.Response | None:
        """Fetch helper delegating to ProxyClient (easy to mock in tests)."""
        return self.client.get(endpoint, timeout=timeout)

    def compose(self) -> ComposeResult:
        with Vertical(id="new_conv_dialog"):
            yield Label("NUEVA CONVERSACIÓN", classes="modal-title")
            yield Label("Título de la sala (opcional)", classes="modal-label")
            yield Input(
                placeholder="ej. Proyecto Final (vacío = Conver #ID)",
                classes="tui-input",
                id="modal_title",
            )
            yield Label("Participantes (click para seleccionar)", classes="modal-label")
            with Grid(id="user_chips_grid"):
                yield UserChip(self.current_user, selected=True, locked=True, id="chip_me")
            yield Label("Cargando usuarios...", id="modal_users_status", classes="modal-hint")
            with Horizontal(classes="modal-buttons"):
                yield Button("Cancelar", id="btn_cancel")
                yield Button("Crear", id="btn_create", variant="primary")

    def on_mount(self) -> None:
        apply_responsive_classes(self)
        self.query_one("#modal_title", Input).focus()
        self._load_users_worker()

    def on_resize(self, event: events.Resize) -> None:
        apply_responsive_classes(self, event.size)

    @work(thread=True)
    def _load_users_worker(self) -> None:
        res = self.api_get("/api/chat/users")
        usernames: list[str] = []
        ok = False
        if res and res.status_code == 200:
            ok = True
            users = self.client.safe_json(res).get("users", [])
            usernames = [
                str(u.get("username", "")).strip().lower()
                for u in users
                if u.get("username")
                and str(u.get("username")).strip().lower() != self.current_user
                and not is_reserved_chat_username(str(u.get("username")))
            ]
        self.app.call_from_thread(self._populate_user_chips, usernames, ok)

    def _populate_user_chips(self, usernames: list[str], ok: bool) -> None:
        grid = self.query_one("#user_chips_grid", Grid)
        status = self.query_one("#modal_users_status", Label)
        for uname in usernames:
            safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", uname)
            grid.mount(UserChip(uname, id=f"chip_{safe_id}"))
        if not ok:
            status.update("No se pudieron cargar otros usuarios (se creará sala individual).")
        elif not usernames:
            status.update("Todavía no hay otros usuarios registrados.")
        else:
            status.update(f"{len(usernames)} usuario(s) disponible(s).")

    def action_cancel(self) -> None:
        self.dismiss(None)

    def _submit(self) -> None:
        title = self.query_one("#modal_title", Input).value.strip()
        participants = [chip.username for chip in self.query(UserChip) if chip.selected]
        self.dismiss((title, participants))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "modal_title":
            self._submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn_create":
            self._submit()
        else:
            self.dismiss(None)


class ConversationCard(Static):
    """Clickable card representing a conversation or new room."""

    def __init__(self, conv_id: int, content: str, classes: str = "conv-card") -> None:
        super().__init__(content, classes=classes)
        self.conv_id = conv_id

    def on_click(self) -> None:
        """Handle mouse click on the conversation card."""
        screen = self.screen
        if isinstance(screen, InboxScreen):
            screen.select_conversation(self.conv_id)


class InboxScreen(BaseTUIScreen):
    """Inbox screen with spacious rectangular cards in a horizontal dot-matrix carousel."""

    SCREEN_COMMANDS = [
        CommandSpec("/help", "Mostrar comandos disponibles", aliases=("help", "?")),
        CommandSpec("/register", "Crear una nueva cuenta de usuario", args="<usuario> [nombre]"),
        CommandSpec("/login", "Cambiar usuario activo (se crea si no existe)", args="<usuario>"),
        CommandSpec("/new", "Crear nueva sala de chat", args='"Título" u1,u2'),
        CommandSpec("/users", "Listar usuarios registrados", aliases=("users",)),
        CommandSpec("/refresh", "Recargar conversaciones", aliases=("refresh", "poll")),
        CommandSpec("/next", "Página siguiente del carrusel", aliases=("next", "n")),
        CommandSpec("/prev", "Página anterior del carrusel", aliases=("prev", "p")),
        CommandSpec("/back", "Volver al menú principal", aliases=("back", "exit", "quit")),
    ]

    BINDINGS = [
        Binding("pageup", "prev_page", "Prev Page", show=False),
        Binding("pagedown", "next_page", "Next Page", show=False),
        Binding("ctrl+left", "prev_page", "Prev Page", show=False),
        Binding("ctrl+right", "next_page", "Next Page", show=False),
        Binding("left", "prev_page", "Prev Page", show=False),
        Binding("right", "next_page", "Next Page", show=False),
        Binding("ctrl+r", "refresh", "Refresh", show=False),
        Binding("escape", "exit_inbox", "Back", show=False),
    ]

    ITEMS_PER_PAGE = 3

    def __init__(self, current_user: str = "marcos", config: ProxyConfig | None = None) -> None:
        super().__init__(config=config)
        self.current_user = current_user.strip().lower()
        self.cached_conversations: list[dict[str, Any]] = []
        self.current_page = 0
        self.total_pages = 1
        self._grid_ready = False

    def compose(self) -> ComposeResult:
        """Compose layout: Header, Cards Grid, Dot Matrix Bar, Feedback Area, Bottom Panel."""
        yield self.compose_header(
            "SELECTOR DE CONVERSACIONES",
            f"usuario: {self.current_user}",
            meta_id="inbox_user_meta",
        )
        yield Grid(id="conversations_grid")
        yield Label("", id="pagination_dots")
        with Vertical(id="inbox_log_container"):
            yield RichLog(
                classes="tui-log",
                id="inbox_log",
                wrap=True,
                min_width=20,
                highlight=False,
                markup=True,
                auto_scroll=True,
            )
        yield self.compose_bottom_panel(
            placeholder="Ingresá ID de sala (ej. 12, 0 para nueva) o: /login <usuario>, /users...",
            status_text=" [0] + Nueva Sala  •  Escribí ID o clickeá tarjeta  •  [PgUp/PgDn] Página  •  [Ctrl+R] Actualizar  •  [Esc] Volver",
            compact_status_text=" [0] Nueva  •  ID o click  •  [←/→] Pág  •  [Ctrl+R] Act  •  [Esc] Volver",
            input_id="inbox_input",
            status_id="inbox_status",
        )

    def on_responsive_resize(self, width: int, height: int) -> None:
        if self._grid_ready and self.is_mounted:
            self.render_grid()

    def on_mount(self) -> None:
        """Fetch inbox and focus input on startup."""
        super().on_mount()
        self.query_one(Input).focus()
        self._sync_user_from_app()
        self.action_refresh()

    def on_screen_resume(self) -> None:
        """Refresh conversations and active user when returning from a chat room."""
        self.query_one(Input).focus()
        self._sync_user_from_app()
        self.action_refresh()

    def _sync_user_from_app(self) -> None:
        app_user = getattr(self.app, "current_user", None)
        if app_user:
            self.current_user = str(app_user)
            self.query_one("#inbox_user_meta", Label).update(f"usuario: {self.current_user}")

    def _ensure_user(self, username: str) -> None:
        self.api_post(
            "/api/chat/auth/register",
            {"username": username, "display_name": username.capitalize()},
        )

    @work(thread=True)
    def action_refresh(self) -> None:
        """Fetch conversations from server in background worker and update UI."""
        self._ensure_user(self.current_user)
        res = self.api_get(f"/api/chat/users/{self.current_user}/conversations")
        if not res or res.status_code != 200:
            self.app.call_from_thread(self._handle_refresh_error)
            return

        data = self.client.safe_json(res)
        conversations = data.get("conversations", [])
        self.app.call_from_thread(self._apply_conversations, conversations)

    def _handle_refresh_error(self) -> None:
        grid = self.query_one("#conversations_grid", Grid)
        grid.remove_children()
        grid.mount(
            Static(
                f"[dim {COLOR_MUTED}]No se pudo conectar con el Reverse Proxy.[/]",
                classes="conv-card",
            )
        )

    def _apply_conversations(self, conversations: list[dict[str, Any]]) -> None:
        self.cached_conversations = conversations
        total_items = 1 + len(self.cached_conversations)  # Card 0 + conversations
        self.total_pages = max(1, (total_items + self.ITEMS_PER_PAGE - 1) // self.ITEMS_PER_PAGE)
        self.current_page = min(self.current_page, self.total_pages - 1)
        self.render_grid()

    def render_grid(self) -> None:
        """Render spacious cards for current page and update dot matrix indicator."""
        self._grid_ready = True
        grid = self.query_one("#conversations_grid", Grid)
        grid.remove_children()

        w = self.size.width or 80
        h = self.size.height or 24
        is_xs = w < 76
        if is_xs:
            card_inner_w = max(20, w - 8)
        else:
            side_pad = 8 if w >= 108 else 4
            gutters = 4 if w >= 108 else 2
            grid_w = max(48, min(w, 152) - side_pad - gutters)
            card_inner_w = max(14, grid_w // 3 - 4)

        sep_len = min(28, max(12, card_inner_w))
        title_limit = max(12, min(24, card_inner_w - 5))
        preview_len = max(14, min(38, card_inner_w - 4))

        all_cards: list[ConversationCard] = []

        if is_xs and h < 28:
            card_0_content = (
                f"[bold {COLOR_PRIMARY}][ 0 ] + Nueva Sala[/]\n"
                f"[dim {COLOR_MUTED}]Click o escribí '0' para crear una sala[/]"
            )
        elif h < 28 or w < 108:
            card_0_content = (
                f"[bold {COLOR_PRIMARY}][ 0 ][/]\n"
                f"[bold {COLOR_FOREGROUND}]Nueva Sala[/]\n"
                f"[bold {COLOR_PRIMARY}]+[/]\n"
                f"[dim {COLOR_MUTED}]Click o escribí '0'[/]\n"
                f"[dim {COLOR_DIM}]para crear una sala[/]"
            )
        else:
            card_0_content = (
                f"[bold {COLOR_PRIMARY}][ 0 ][/]\n"
                f"[bold {COLOR_FOREGROUND}]Nueva Sala[/]\n\n"
                f"[bold {COLOR_PRIMARY}]+[/]\n\n"
                f"[dim {COLOR_MUTED}]Click o escribí '0'[/]\n"
                f"[dim {COLOR_DIM}]para crear una sala[/]"
            )
        all_cards.append(
            ConversationCard(conv_id=0, content=card_0_content, classes="conv-card card-new")
        )

        max_msgs = 1 if (is_xs and h < 28) else (2 if h < 24 else 3)
        for c in self.cached_conversations:
            cid = c.get("id", 0)
            raw_title = c.get("title", "Untitled")
            title = raw_title[:title_limit] + "..." if len(raw_title) > title_limit else raw_title
            last_msgs = c.get("last_messages", [])

            lines: list[str] = [
                f"[bold {COLOR_PRIMARY}]#{cid}[/]  [bold #f5f5f5]{escape(title)}[/]",
            ]
            if not (is_xs and h < 26):
                lines.append(f"[dim {COLOR_RULE}]{'─' * sep_len}[/]")

            if last_msgs:
                for m in last_msgs[-max_msgs:]:
                    lines.append(
                        format_message_preview(
                            sender=m.get("sender", "unknown"),
                            content=m.get("content", ""),
                            created_at=m.get("created_at", ""),
                            current_user=self.current_user,
                            max_len=preview_len,
                        )
                    )
            else:
                if not (is_xs and h < 28):
                    lines.append("")
                lines.append(f"[dim {COLOR_DIM}](sala vacía)[/]")
                if card_inner_w >= 20 and not (is_xs and h < 26):
                    lines.append(f"[dim {COLOR_RULE}]Sin mensajes todavía[/]")

            all_cards.append(
                ConversationCard(conv_id=cid, content="\n".join(lines), classes="conv-card")
            )

        start = self.current_page * self.ITEMS_PER_PAGE
        end = min(start + self.ITEMS_PER_PAGE, len(all_cards))

        for card in all_cards[start:end]:
            grid.mount(card)

        dots_label = self.query_one("#pagination_dots", Label)
        dots_label.update(format_dot_matrix(self.current_page, self.total_pages, compact=is_xs))

    def action_next_page(self) -> None:
        """Switch to next page in carousel."""
        if self.current_page < self.total_pages - 1:
            self.current_page += 1
            self.render_grid()

    def action_prev_page(self) -> None:
        """Switch to previous page in carousel."""
        if self.current_page > 0:
            self.current_page -= 1
            self.render_grid()

    def action_exit_inbox(self) -> None:
        self.app.pop_screen()

    def select_conversation(self, conv_id: int) -> None:
        """Opens a conversation by ID or launches the New Room modal if 0."""
        if conv_id == 0:
            self.app.push_screen(
                NewConversationModal(self.current_user, config=self.config),
                callback=self._on_new_modal_result,
            )
            return
        self._open_conversation_worker(conv_id)

    def _on_new_modal_result(self, result: tuple[str, list[str]] | None) -> None:
        if result is None:
            return
        title, participants = result
        self._create_conversation_worker(title, participants)

    @work(thread=True)
    def _open_conversation_worker(self, conv_id: int) -> None:
        res = self.api_get(f"/api/chat/conversations/{conv_id}/messages")
        self.app.call_from_thread(self._handle_open_conversation, conv_id, res)

    def _handle_open_conversation(self, conv_id: int, res: requests.Response | None) -> None:
        log = self.query_one(RichLog)
        if res and res.status_code == 200:
            data = self.client.safe_json(res)
            title = data.get("title", f"Conversation #{conv_id}")
            self.app.push_screen(
                ChatScreen(
                    conv_id=conv_id,
                    title=title,
                    current_user=self.current_user,
                    config=self.config,
                )
            )
        else:
            log.write(format_system_event(f"No se encontró la conversación #{conv_id}."))

    @work(thread=True)
    def _create_conversation_worker(self, title: str, participants: list[str]) -> None:
        final_participants = list(participants)
        if self.current_user not in final_participants:
            final_participants.append(self.current_user)
        res = self.api_post(
            "/api/chat/conversations",
            {"title": title, "participants": final_participants},
        )
        self.app.call_from_thread(self._handle_create_conversation, res)

    def _handle_create_conversation(self, res: requests.Response | None) -> None:
        log = self.query_one(RichLog)
        if res and res.status_code == 201:
            cid = int(self.client.safe_json(res).get("conversation_id", 0))
            self.action_refresh()
            if cid > 0:
                self._open_conversation_worker(cid)
        else:
            err_msg = self.client.safe_json(res).get("error") or "No se pudo crear la conversación."
            log.write(format_system_event(escape(str(err_msg))))

    @work(thread=True)
    def _register_user_worker(self, new_user: str, display_name: str) -> None:
        res = self.api_post(
            "/api/chat/auth/register",
            {"username": new_user, "display_name": display_name},
        )
        self.app.call_from_thread(self._handle_register_result, new_user, res)

    def _handle_register_result(self, new_user: str, res: requests.Response | None) -> None:
        log = self.query_one(RichLog)
        if res and res.status_code in (200, 201):
            self.current_user = new_user
            app_state: Any = self.app
            app_state.current_user = self.current_user
            self.query_one("#inbox_user_meta", Label).update(f"usuario: {self.current_user}")
            self.current_page = 0
            self.action_refresh()
            status_msg = self.client.safe_json(res).get("status", "registered")
            log.write(
                format_system_event(
                    f"Usuario '{escape(new_user)}' ({status_msg}). Usuario activo cambiado."
                )
            )
        else:
            log.write(format_system_event("No se pudo registrar el usuario."))

    @work(thread=True)
    def _fetch_users_worker(self) -> None:
        res = self.api_get("/api/chat/users")
        self.app.call_from_thread(self._handle_users_result, res)

    def _handle_users_result(self, res: requests.Response | None) -> None:
        log = self.query_one(RichLog)
        if not res or res.status_code != 200:
            log.write(format_system_event("No se pudieron obtener los usuarios."))
            return
        users = self.client.safe_json(res).get("users", [])
        if not users:
            log.write(format_system_event("No hay usuarios registrados."))
            return
        items: list[str] = []
        for u in users:
            un = u.get("username", "")
            badge = f" [bold {COLOR_PRIMARY}](vos)[/]" if un == self.current_user else ""
            items.append(f"[bold {COLOR_FOREGROUND}]{escape(un)}[/]{badge}")
        log.write(
            f"[bold {COLOR_PRIMARY}]Usuarios registrados ({len(users)}):[/] " + "  •  ".join(items)
        )

    def on_input_submitted(self, event: Input.Submitted) -> None:
        raw_text = event.value.strip()
        if not raw_text:
            return

        event.input.value = ""
        self.record_input_history(raw_text)
        log = self.query_one(RichLog)
        if self.handle_common_command(raw_text):
            return

        text = raw_text.lstrip("/")
        parts = text.split()
        if not parts:
            self.show_help()
            return
        cmd = parts[0].lower()

        if cmd in ("exit", "back", "quit"):
            self.app.pop_screen()
            return
        elif cmd in ("refresh", "poll"):
            self.action_refresh()
            return
        elif cmd in ("next", "n"):
            self.action_next_page()
            return
        elif cmd in ("prev", "p"):
            self.action_prev_page()
            return
        elif cmd == "0":
            self.select_conversation(0)
            return
        elif cmd.isdigit():
            self.select_conversation(int(cmd))
            return
        elif cmd == "open" and len(parts) > 1 and parts[1].isdigit():
            self.select_conversation(int(parts[1]))
            return
        elif cmd == "register":
            if len(parts) < 2:
                log.write(format_system_event("Uso: /register <usuario> [nombre]"))
                return
            new_user = parts[1].strip().lower()
            if is_reserved_chat_username(new_user):
                log.write(
                    format_status_err(
                        f"El usuario '{escape(new_user)}' está reservado para el sistema/IA."
                    )
                )
                return
            display_name = " ".join(parts[2:]).strip() or new_user.capitalize()
            self._register_user_worker(new_user, display_name)
            return
        elif cmd == "login":
            if len(parts) < 2:
                log.write(format_system_event("Uso: /login <usuario>"))
                return
            target_user = parts[1].strip().lower()
            if is_reserved_chat_username(target_user):
                log.write(
                    format_status_err(
                        f"No podés iniciar sesión como '{escape(target_user)}' (usuario reservado)."
                    )
                )
                return
            self.current_user = target_user
            app_state: Any = self.app
            app_state.current_user = self.current_user
            self.query_one("#inbox_user_meta", Label).update(f"usuario: {self.current_user}")
            self.current_page = 0
            self.action_refresh()
            log.write(
                format_system_event(f"Usuario activo cambiado a '{escape(self.current_user)}'.")
            )
            return
        elif cmd == "users":
            self._fetch_users_worker()
            return
        elif cmd == "new":
            raw = text[4:].strip()
            parsed = parse_new_conversation_args(raw)
            if not parsed:
                self.select_conversation(0)
                return
            title, participants = parsed
            self._create_conversation_worker(title, participants)
            return
        else:
            log.write(
                format_system_event(
                    f"Comando desconocido '{escape(raw_text)}'. Ingresá un ID de sala (ej. 12, 0) o '/login <usuario>'."
                )
            )
