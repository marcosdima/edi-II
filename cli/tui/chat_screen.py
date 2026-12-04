import json
import ssl
from typing import Any

import requests
import websockets
from rich.markup import escape
from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Input, Label, RichLog
from textual.worker import Worker

from ..config import ProxyConfig, is_reserved_chat_username
from .base_screen import BaseTUIScreen, CommandSpec
from .theme import (
    COLOR_MUTED,
    COLOR_SECONDARY,
    COLOR_TEXT,
    format_argentina_time,
    format_chat_message,
    format_status_err,
    format_system_event,
    render_ai_markdown,
)


class ChatScreen(BaseTUIScreen):
    """Chat conversation screen with scrolling history, background workers, and centered input."""

    SCREEN_COMMANDS = [
        CommandSpec("/help", "Mostrar comandos y directivas disponibles", aliases=("help", "?")),
        CommandSpec("/login", "Cambiar usuario activo", args="<usuario>"),
        CommandSpec("/refresh", "Recargar mensajes recientes", aliases=("poll",)),
        CommandSpec("/clear", "Limpiar vista local de mensajes", aliases=("clear", "cls")),
        CommandSpec("/title", "Renombrar esta sala (servidor)", args="<nombre>"),
        CommandSpec("/invite", "Invitar un usuario registrado a la sala", args="<usuario>"),
        CommandSpec(
            "/ai",
            "Consultar al asistente IA (o @ai <pregunta>)",
            args="<pregunta>",
            aliases=("ask",),
        ),
        CommandSpec(
            "/raw",
            "Alternar mensajes de IA entre Markdown y .md crudo (Ctrl+T)",
            aliases=("raw", "md", "/md"),
        ),
        CommandSpec("/members", "Listar participantes de la sala (servidor)"),
        CommandSpec("/leave", "Salir de esta sala (servidor)"),
        CommandSpec("/back", "Volver al selector de conversaciones", aliases=("/exit", "/quit")),
    ]

    BINDINGS = [
        Binding("ctrl+r", "refresh", "Refresh", show=False),
        Binding("ctrl+l", "clear_log", "Clear", show=False),
        Binding("ctrl+t", "toggle_raw_md", "Raw MD", show=False),
        Binding("escape", "exit_chat", "Back", show=False),
    ]

    def __init__(
        self,
        conv_id: int,
        title: str,
        current_user: str,
        config: ProxyConfig | None = None,
    ) -> None:
        super().__init__(config=config)
        self.conv_id = conv_id
        self.conv_title = title
        self.current_user = current_user
        self.last_seen_id = 0
        self.raw_ai_markdown = False
        self._message_history: list[tuple[str, str, str]] = []
        self._ws_worker: Worker[None] | None = None

    def compose(self) -> ComposeResult:
        """Compose the layout: Header, Scrolling Message Log, Centered Input Panel."""
        yield self.compose_header(
            f"#{self.conv_id} {self.conv_title}",
            f"usuario: {self.current_user}  |  https",
            title_id="header_title",
            meta_id="chat_user_meta",
        )
        yield self.compose_log_body("message_log")
        yield self.compose_bottom_panel(
            placeholder="Escribí un mensaje o /back, /login <usuario>, /ai <pregunta>, /help...",
            status_text=" [Esc] Volver  •  [Ctrl+R] Actualizar  •  [Ctrl+T] .md crudo  •  / Comandos",
            compact_status_text=" [Esc] Volver  •  [Ctrl+T] .md  •  / Cmds",
            input_id="chat_input",
            status_id="status_bar",
        )

    def on_mount(self) -> None:
        """Focus the input field and load message history on startup."""
        super().on_mount()
        self.query_one(Input).focus()
        app_user = getattr(self.app, "current_user", None)
        if app_user:
            self.current_user = str(app_user)
            self.query_one("#chat_user_meta", Label).update(
                f"usuario: {self.current_user}  |  https"
            )

        self.action_refresh()
        self._ws_worker = self.listen_websocket()

    def on_unmount(self) -> None:
        """Cancel active WebSocket listener when leaving the chat screen."""
        if self._ws_worker is not None:
            self._ws_worker.cancel()

    def _write_message(
        self,
        log: RichLog,
        sender: str,
        content: str,
        created_at: str,
        *,
        record: bool = True,
    ) -> None:
        """Render a chat message, formatting AI replies as Markdown or raw .md."""
        if record:
            self._message_history.append((sender, content, created_at))
        if sender == "ai":
            time_str = format_argentina_time(created_at)
            mode_badge = f" [dim {COLOR_MUTED}](.md crudo)[/]" if self.raw_ai_markdown else ""
            log.write(
                f"[dim {COLOR_MUTED}]{escape(time_str)}[/]  "
                f"[bold {COLOR_SECONDARY}]ai[/]{mode_badge}"
            )
            cleaned = content.strip()
            if not cleaned:
                log.write(Text("(sin contenido)", style=f"dim {COLOR_MUTED}"))
            elif self.raw_ai_markdown:
                log.write(Text(cleaned, style=COLOR_TEXT))
            else:
                log.write(render_ai_markdown(cleaned))
            return
        log.write(
            format_chat_message(
                sender=sender,
                content=content,
                created_at=created_at,
                current_user=self.current_user,
            )
        )

    def action_toggle_raw_md(self) -> None:
        """Toggle AI messages between rendered Markdown and raw .md source."""
        self.raw_ai_markdown = not self.raw_ai_markdown
        log = self.query_one(RichLog)
        log.clear()
        for sender, content, created_at in self._message_history:
            self._write_message(log, sender, content, created_at, record=False)
        mode_label = ".md crudo ACTIVADO" if self.raw_ai_markdown else "Markdown renderizado"
        self.query_one("#status_bar", Label).update(
            f" Vista IA: {mode_label}  •  [Ctrl+T / /raw] Alternar  •  [Esc] Volver"
        )

    @work(exclusive=True, group="ws_listener")
    async def listen_websocket(self) -> None:
        """Stream real-time incoming messages over WSS through Nginx."""
        ws_url = (
            f"{self.config.wss_url}{self.config.base_path}/api/chat/ws/conversations/{self.conv_id}"
        )
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE

        try:
            headers = self.config.default_headers
            async with websockets.connect(
                ws_url,
                ssl=ssl_ctx,
                additional_headers=headers or None,
            ) as ws:
                async for raw_msg in ws:
                    if not isinstance(raw_msg, str):
                        continue
                    try:
                        data = json.loads(raw_msg)
                    except ValueError:
                        continue
                    if data.get("type") != "chat_message":
                        continue
                    msg_id = int(data.get("id", 0))
                    if msg_id > self.last_seen_id:
                        self._write_message(
                            self.query_one(RichLog),
                            sender=str(data.get("sender", "unknown")),
                            content=str(data.get("content", "")),
                            created_at=str(data.get("created_at", "")),
                        )
                        self.last_seen_id = max(self.last_seen_id, msg_id)
        except Exception:
            # Graceful fallback: manual Ctrl+R refresh remains available
            pass

    @work(thread=True)
    def action_refresh(self) -> None:
        """Fetch and render new messages from the Reverse Proxy in worker thread."""
        res = self.api_get(f"/api/chat/conversations/{self.conv_id}/messages")
        self.app.call_from_thread(self._handle_refresh_response, res)

    def _handle_refresh_response(self, res: requests.Response | None) -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#status_bar", Label)

        if not res or res.status_code != 200:
            status.update(" [!] No se pudo contactar al servidor. Presioná Ctrl+R para reintentar.")
            return

        data = self.client.safe_json(res)
        if not data:
            status.update(" [!] Respuesta inválida del servidor.")
            return

        messages = data.get("messages", [])
        server_title = data.get("title")
        if server_title and server_title != self.conv_title:
            self.conv_title = server_title
            self.query_one("#header_title", Label).update(
                f"#{self.conv_id} {escape(self.conv_title)}"
            )

        new_count = 0
        for m in messages:
            msg_id = m.get("id", 0)
            if msg_id > self.last_seen_id:
                self._write_message(
                    log,
                    sender=str(m.get("sender", "unknown")),
                    content=str(m.get("content", "")),
                    created_at=str(m.get("created_at", "")),
                )
                self.last_seen_id = max(self.last_seen_id, msg_id)
                new_count += 1

        status.update(
            f" [Ctrl+R] Actualizado ({new_count} nuevo(s))  •  [Esc] Volver a la bandeja  •  Escribí /help para directivas"
        )

    def action_clear_log(self) -> None:
        """Clears the local chat log display."""
        self._message_history.clear()
        log = self.query_one(RichLog)
        log.clear()
        log.write(format_system_event("Pantalla limpiada. Presioná Ctrl+R para recargar."))

    def action_exit_chat(self) -> None:
        """Exit the conversation and return to inbox."""
        self.app.pop_screen()

    @work(thread=True)
    def send_message_worker(self, text: str) -> None:
        res = self.api_post(
            f"/api/chat/conversations/{self.conv_id}/messages",
            {"sender": self.current_user, "content": text},
            timeout=30,
        )
        self.app.call_from_thread(self._handle_message_response, res, text)

    def _handle_message_response(self, res: requests.Response | None, text: str) -> None:
        log = self.query_one(RichLog)
        if not res:
            log.write(format_system_event("No se pudo conectar con el Reverse Proxy."))
            return

        if res.status_code == 201:
            m = self.client.safe_json(res)
            msg_id = int(m.get("id", 0))
            if msg_id > self.last_seen_id:
                self._write_message(
                    log,
                    sender=self.current_user,
                    content=text,
                    created_at=str(m.get("created_at", "")),
                )
                self.last_seen_id = max(self.last_seen_id, msg_id)
        elif res.status_code == 200:
            data = self.client.safe_json(res)
            directive = data.get("directive", "")
            if directive == "/title":
                new_title = text.split(maxsplit=1)[1].strip() if " " in text else self.conv_title
                self.conv_title = new_title
                self.query_one("#header_title", Label).update(
                    f"#{self.conv_id} {escape(self.conv_title)}"
                )
                log.write(
                    format_system_event(escape(str(data.get("message", "Título actualizado."))))
                )
            elif directive == "/members":
                members = [escape(m.get("username", "")) for m in data.get("members", [])]
                log.write(format_system_event(f"Participantes: {', '.join(members)}"))
            elif directive == "/invite":
                log.write(format_system_event(escape(data.get("message", "Usuario invitado."))))
            elif directive == "/ai":
                for msg_key in ("user_message", "ai_message"):
                    m_obj = data.get(msg_key)
                    if isinstance(m_obj, dict):
                        m_id = int(m_obj.get("id", 0))
                        if m_id > self.last_seen_id:
                            self._write_message(
                                log,
                                sender=str(m_obj.get("sender", "ai")),
                                content=str(m_obj.get("content", "")),
                                created_at=str(m_obj.get("created_at", "")),
                            )
                            self.last_seen_id = max(self.last_seen_id, m_id)
            elif directive == "/leave":
                log.write(format_system_event(data.get("message", "Saliste de la conversación.")))
                if len(self.app.screen_stack) > 1:
                    self.app.pop_screen()
            else:
                log.write(format_system_event(f"Directiva ejecutada: {escape(res.text)}"))
        elif res.status_code == 400:
            err_msg = self.client.safe_json(res).get("error") or res.text
            log.write(format_system_event(escape(str(err_msg))))
        elif res.status_code == 403:
            log.write(
                format_system_event("Acceso denegado: no sos participante activo de este chat.")
            )
        elif res.status_code == 429:
            log.write(
                format_system_event("Límite de tasa alcanzado: Nginx bloqueó el envío (HTTP 429).")
            )
        else:
            log.write(format_system_event(f"Error ({res.status_code}): {escape(res.text)}"))

    @work(thread=True)
    def _switch_user_worker(self, username: str) -> None:
        self.api_post(
            "/api/chat/auth/register",
            {"username": username, "display_name": username.capitalize()},
        )
        res = self.api_get(f"/api/chat/users/{username}/conversations")
        is_member = True
        if res and res.status_code == 200:
            convs = self.client.safe_json(res).get("conversations", [])
            is_member = any(c.get("id") == self.conv_id for c in convs)
        self.app.call_from_thread(self._handle_switch_user_result, username, is_member)

    def _handle_switch_user_result(self, username: str, is_member: bool) -> None:
        if not is_member:
            if len(self.app.screen_stack) > 1:
                self.app.pop_screen()
                try:
                    self.app.screen.query_one(RichLog).write(
                        format_system_event(
                            f"El usuario '{escape(username)}' no participa en '{escape(self.conv_title)}'."
                        )
                    )
                except Exception:
                    pass
            return

        self.query_one(RichLog).write(
            format_system_event(f"Usuario activo cambiado a '{escape(username)}'.")
        )

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Process message submission or system directives."""
        text = event.value.strip()
        if not text:
            return

        event.input.value = ""
        self.record_input_history(text)
        log = self.query_one(RichLog)

        cmd_lower = text.split()[0].lower()
        if text.lower() in ("/back", "/exit", "/quit", "/conversations", "back", "exit", "leave"):
            self.app.pop_screen()
            return
        if cmd_lower in ("/login", "login"):
            parts = text.split()
            if len(parts) > 1:
                new_user = parts[1].strip().lower()
                if is_reserved_chat_username(new_user):
                    log.write(
                        format_status_err(
                            f"No podés iniciar sesión como '{escape(new_user)}' (usuario reservado)."
                        )
                    )
                    return
                self.current_user = new_user
                app_state: Any = self.app
                app_state.current_user = new_user
                self.query_one("#chat_user_meta", Label).update(
                    f"user: {self.current_user}  |  https"
                )
                self._switch_user_worker(new_user)
            else:
                log.write(format_system_event("Uso: /login <usuario>"))
            return
        if text.lower() in ("/help", "help", "?"):
            self.show_help("Comandos y Directivas Disponibles:")
            return
        if text.lower() == "/clear":
            self.action_clear_log()
            return
        if cmd_lower in ("/raw", "raw", "/md", "md"):
            self.action_toggle_raw_md()
            return
        if text.lower() in ("/refresh", "/poll"):
            self.action_refresh()
            return
        if text.startswith("/"):
            cmd_token = text.split()[0].lower()
            server_directives = {"/title", "/members", "/invite", "/ai", "/ask", "/@ai", "/leave"}
            if cmd_token not in server_directives:
                log.write(
                    format_system_event(
                        f"Comando desconocido '{escape(cmd_token)}'. Escribí /help para ver opciones."
                    )
                )
                return

        self.send_message_worker(text)
