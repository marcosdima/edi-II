"""Dedicated Client connection screen and connected Client workspace."""

import json
import re
from pathlib import Path
from typing import Any

from rich.markup import escape
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Input, Label, RichLog, Select, Static

from ..client import ProxyClient
from ..config import ProxyConfig, build_proxy_config_from_inputs, get_proxy_config
from .ai_screen import AIScreen
from .base_screen import BaseTUIScreen, CommandSpec
from .inbox_screen import InboxScreen
from .main_screen import MenuCard
from .theme import (
    COLOR_FOREGROUND,
    COLOR_MUTED,
    COLOR_PRIMARY,
    format_section_header,
    format_status_err,
    format_status_ok,
    format_system_event,
)

_USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
LAST_CONNECT_FILE = Path.home() / ".config" / "edi2-proxy" / "last_connection.json"

COUNTRY_OPTIONS: list[tuple[str, str]] = [
    ("AR — Argentina", "AR"),
    ("US — Estados Unidos", "US"),
    ("BR — Brasil", "BR"),
    ("ES — España", "ES"),
    ("UY — Uruguay", "UY"),
    ("CL — Chile", "CL"),
    ("KP — Corea del Norte (Bloqueado)", "KP"),
    ("RU — Rusia (Bloqueado)", "RU"),
    ("IR — Irán (Bloqueado)", "IR"),
    ("BLOCKED — Prueba GeoIP (Bloqueado)", "BLOCKED"),
]


CONNECTION_MODE_OPTIONS: list[tuple[str, str]] = [
    ("Localhost (https://localhost)", "localhost"),
    ("Ngrok (.ngrok-free.dev)", "ngrok_dev"),
    ("Ngrok (.ngrok-free.app)", "ngrok_app"),
    ("URL personalizada", "custom"),
]


def _local_default_url() -> str:
    """Return the local HTTPS URL for the configured local proxy port."""
    env_cfg = get_proxy_config()
    return (
        "https://localhost"
        if env_cfg.https_port == 443
        else f"https://localhost:{env_cfg.https_port}"
    )


def _infer_connection_mode(https_url: str) -> str:
    """Infer initial connection mode from a ProxyConfig URL."""
    lower = https_url.strip().lower()
    if ".ngrok-free.app" in lower:
        return "ngrok_app"
    if "ngrok" in lower:
        return "ngrok_dev"
    if not lower or "localhost" in lower or "127.0.0.1" in lower:
        return "localhost"
    return "custom"


def resolve_server_url(raw_url: str, mode: str) -> str:
    """Expand ngrok IDs/subdomains into full HTTPS URLs while keeping full URLs intact."""
    val = raw_url.strip()
    if not val or mode not in ("ngrok", "ngrok_dev", "ngrok_app"):
        return val
    if "://" in val:
        return val
    cleaned = val.strip("/")
    if "." in cleaned:
        return f"https://{cleaned}"
    suffix = "ngrok-free.app" if mode == "ngrok_app" else "ngrok-free.dev"
    return f"https://{cleaned}.{suffix}"


def _default_local_config() -> ProxyConfig:
    """Return local default ProxyConfig (localhost + configured local HTTPS port)."""
    return build_proxy_config_from_inputs(_local_default_url(), "/", "AR")


def load_last_connection() -> dict[str, str]:
    """Load the last used client connection form values from disk."""
    try:
        if not LAST_CONNECT_FILE.is_file():
            return {}
        data = json.loads(LAST_CONNECT_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        return {
            str(k): str(v)
            for k, v in data.items()
            if k in ("mode", "url", "path", "user", "country") and isinstance(v, str)
        }
    except (OSError, ValueError):
        return {}


def save_last_connection(*, mode: str, url: str, path: str, user: str, country: str) -> None:
    """Persist the last used client connection form values to disk."""
    if not url.strip():
        return
    try:
        LAST_CONNECT_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "mode": mode,
            "url": url.strip(),
            "path": path.strip() or "/",
            "user": user.strip().lower(),
            "country": country.strip().upper() or "AR",
        }
        LAST_CONNECT_FILE.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        pass


CLIENT_CARDS: list[tuple[str, str, str, str]] = [
    ("1", "SALAS DE CHAT", "Mensajería en tiempo real (WSS)", "action_open_chat"),
    ("2", "ASISTENTE IA", "Consultas LLM vía proxy reverso", "action_open_ai"),
    (
        "3",
        "INFO DE CONEXIÓN",
        "Salud y metadatos del servidor",
        "action_check_connection",
    ),
    ("4", "DESCONECTAR", "Cambiar ruta, servidor o usuario", "action_disconnect"),
]


class ClientConnectScreen(BaseTUIScreen):
    """Form screen asking server URL, optional path, username, and country to connect."""

    BINDINGS = [
        Binding("escape", "go_back", "Volver", show=False),
    ]

    def __init__(self, config: ProxyConfig | None = None) -> None:
        self._saved_form: dict[str, str] = {} if config is not None else load_last_connection()
        initial_cfg = config
        if initial_cfg is None:
            saved_url = self._saved_form.get("url", "").strip()
            saved_mode = self._saved_form.get("mode", "localhost")
            if saved_url:
                resolved = resolve_server_url(saved_url, saved_mode)
                initial_cfg = build_proxy_config_from_inputs(
                    resolved,
                    self._saved_form.get("path", "/"),
                    self._saved_form.get("country", "AR"),
                )
            else:
                initial_cfg = _default_local_config()
        super().__init__(config=initial_cfg)
        self._connecting = False

    def compose(self) -> ComposeResult:
        app_user = str(
            self._saved_form.get("user") or getattr(self.app, "current_user", "marcos") or "marcos"
        )
        default_path = self._saved_form.get("path") or self.config.base_path or "/"
        raw_country = self._saved_form.get("country") or self.config.country_code
        default_country = (
            raw_country if raw_country in {code for _, code in COUNTRY_OPTIONS} else "AR"
        )
        valid_modes = {val for _, val in CONNECTION_MODE_OPTIONS}
        saved_mode = self._saved_form.get("mode", "")
        default_mode = (
            saved_mode
            if saved_mode in valid_modes
            else _infer_connection_mode(self.config.https_url)
        )
        default_url_value = self._saved_form.get("url") or self.config.https_url
        if default_mode in ("ngrok_dev", "ngrok_app"):
            for sfx in (".ngrok-free.dev", ".ngrok-free.app"):
                if sfx in default_url_value:
                    default_url_value = (
                        default_url_value.replace("https://", "")
                        .replace("http://", "")
                        .split(sfx)[0]
                    )
                    break
        is_ngrok = default_mode in ("ngrok_dev", "ngrok_app")
        ngrok_suffix = ".ngrok-free.app" if default_mode == "ngrok_app" else ".ngrok-free.dev"
        with Vertical(id="connect_wrapper"):
            with Vertical(id="connect_panel"):
                yield Label("CONECTAR AL SERVIDOR", classes="modal-title")
                yield Label(
                    "Elegí el destino (Localhost, Ngrok o URL personalizada).",
                    classes="modal-hint",
                )

                yield Label("Destino", classes="modal-label")
                yield Select(
                    CONNECTION_MODE_OPTIONS,
                    value=default_mode,
                    allow_blank=False,
                    id="conn_mode",
                )

                with Horizontal(classes="connect-row"):
                    with Vertical(classes="connect-col-wide"):
                        yield Label(
                            f"ID ngrok (sin https:// ni {ngrok_suffix})"
                            if is_ngrok
                            else "URL / Host del servidor",
                            id="conn_url_label",
                            classes="modal-label",
                        )
                        yield Input(
                            value=default_url_value,
                            placeholder=(
                                "ej. abc123 (o pegá la URL completa)"
                                if is_ngrok
                                else "ej. https://localhost"
                            ),
                            classes="tui-input",
                            id="conn_url",
                        )
                    with Vertical(classes="connect-col-narrow"):
                        yield Label("Ruta base (opcional)", classes="modal-label")
                        yield Input(
                            value=default_path,
                            placeholder="ej. / o /proxy",
                            classes="tui-input",
                            id="conn_path",
                        )

                yield Label("Usuario", classes="modal-label")
                yield Input(
                    value=app_user,
                    placeholder="ej. marcos",
                    classes="tui-input",
                    id="conn_user",
                )

                yield Label("País (X-Country-Code)", classes="modal-label")
                yield Select(
                    COUNTRY_OPTIONS,
                    value=default_country,
                    allow_blank=False,
                    id="conn_country",
                )

                yield Label("", id="conn_preview", classes="modal-hint")
                yield Label("", id="conn_status", classes="modal-hint")

                with Horizontal(classes="modal-buttons"):
                    yield Button("Volver", id="btn_conn_back")
                    yield Button("Conectar", id="btn_connect", variant="primary")

    def on_mount(self) -> None:
        super().on_mount()
        self._refresh_preview()
        self.query_one("#conn_url", Input).focus()

    def _selected_mode(self) -> str:
        mode_val = self.query_one("#conn_mode", Select).value
        return str(mode_val).strip().lower() if isinstance(mode_val, str) else "localhost"

    def _apply_mode_ui(self, mode: str) -> None:
        url_label = self.query_one("#conn_url_label", Label)
        url_input = self.query_one("#conn_url", Input)
        path_input = self.query_one("#conn_path", Input)
        current_val = url_input.value.strip()

        if mode in ("ngrok_dev", "ngrok_app"):
            suffix = ".ngrok-free.app" if mode == "ngrok_app" else ".ngrok-free.dev"
            url_label.update(f"ID ngrok (sin https:// ni {suffix})")
            url_input.placeholder = "ej. abc123 (o pegá la URL completa)"
            if current_val.startswith(
                ("https://localhost", "http://localhost", "https://127.0.0.1")
            ):
                url_input.value = ""
            url_input.focus()
        elif mode == "localhost":
            url_label.update("URL / Host del servidor")
            url_input.placeholder = "ej. https://localhost"
            if not current_val or ("://" not in current_val and "." not in current_val):
                url_input.value = _local_default_url()
            if not path_input.value.strip():
                path_input.value = "/"
        else:
            url_label.update("URL / Host del servidor")
            url_input.placeholder = "ej. https://mi-servidor.com:8443"
            if current_val == _local_default_url():
                url_input.value = ""
            url_input.focus()

    def _build_config_from_form(self) -> tuple[ProxyConfig, str]:
        mode = self._selected_mode()
        raw_url = self.query_one("#conn_url", Input).value.strip()
        server_url = resolve_server_url(raw_url, mode)
        base_path = self.query_one("#conn_path", Input).value.strip()
        username = self.query_one("#conn_user", Input).value.strip().lower()
        country_val = self.query_one("#conn_country", Select).value
        country = str(country_val).strip().upper() if isinstance(country_val, str) else "AR"
        cfg = build_proxy_config_from_inputs(
            server_url=server_url,
            base_path=base_path,
            country_code=country,
        )
        return cfg, username

    def _refresh_preview(self) -> None:
        raw_url = self.query_one("#conn_url", Input).value.strip()
        if not raw_url:
            hint = (
                "ingresá ID de ngrok"
                if self._selected_mode() in ("ngrok_dev", "ngrok_app")
                else "ingresá URL/host"
            )
            self.query_one("#conn_preview", Label).update(f"Target: ({hint})")
            return
        cfg, _ = self._build_config_from_form()
        self.query_one("#conn_preview", Label).update(
            f"Target: {cfg.full_https_url}/api/...  (País: {cfg.country_code})"
        )

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id in ("conn_url", "conn_path"):
            self._refresh_preview()
        else:
            super().on_input_changed(event)

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "conn_mode":
            self._apply_mode_ui(self._selected_mode())
            self._refresh_preview()
        elif event.select.id == "conn_country":
            self._refresh_preview()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id in ("conn_url", "conn_path", "conn_user"):
            self._attempt_connect()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn_connect":
            self._attempt_connect()
        elif event.button.id == "btn_conn_back":
            self.action_go_back()

    def _save_current_form(self) -> None:
        if not self.is_mounted:
            return
        try:
            mode = self._selected_mode()
            raw_url = self.query_one("#conn_url", Input).value.strip()
            base_path = self.query_one("#conn_path", Input).value.strip()
            username = self.query_one("#conn_user", Input).value.strip().lower()
            country_val = self.query_one("#conn_country", Select).value
            country = str(country_val).strip().upper() if isinstance(country_val, str) else "AR"
            save_last_connection(
                mode=mode,
                url=raw_url,
                path=base_path,
                user=username,
                country=country,
            )
        except Exception:
            pass

    def on_unmount(self) -> None:
        self._save_current_form()

    def action_go_back(self) -> None:
        self._save_current_form()
        if len(self.app.screen_stack) > 1:
            self.app.pop_screen()
        else:
            self.app.exit()

    def _attempt_connect(self) -> None:
        if self._connecting:
            return
        status = self.query_one("#conn_status", Label)
        raw_url = self.query_one("#conn_url", Input).value.strip()
        raw_user = self.query_one("#conn_user", Input).value.strip().lower()

        if not raw_url:
            status.update("")
            status.display = False
            self.show_toast(
                "URL requerida",
                "Ingresá la URL o host del servidor antes de conectar.",
                kind="error",
            )
            self.query_one("#conn_url", Input).focus()
            return
        if not raw_user or not _USERNAME_RE.fullmatch(raw_user):
            status.update("")
            status.display = False
            self.show_toast(
                "Usuario inválido",
                "Usá solo letras, números, '.', '_' o '-' (máx. 80 caracteres).",
                kind="error",
            )
            self.query_one("#conn_user", Input).focus()
            return

        self._save_current_form()
        cfg, username = self._build_config_from_form()
        self._connecting = True
        status.update(f"Conectando a {cfg.full_https_url}...")
        status.display = True
        self._connect_worker(cfg, username)

    @work(thread=True)
    def _connect_worker(self, cfg: ProxyConfig, username: str) -> None:
        client = ProxyClient(cfg)
        gateway_res = client.get("/", timeout=6)
        if gateway_res is None:
            self.app.call_from_thread(
                self._on_connect_result,
                False,
                cfg,
                username,
                "Error de conexión",
                f"No se pudo conectar a {cfg.full_https_url}. Verificá la URL, el path/puerto y que el servidor esté levantado.",
            )
            return
        if gateway_res.status_code != 200:
            err_title, err_detail = ProxyClient.describe_error(
                gateway_res, context=f"{cfg.full_https_url}/"
            )
            if gateway_res.status_code == 403 and cfg.country_code:
                err_detail = f"{err_detail}\nCabecera enviada: X-Country-Code: {cfg.country_code}"
            self.app.call_from_thread(
                self._on_connect_result,
                False,
                cfg,
                username,
                err_title,
                err_detail,
            )
            return

        self.app.call_from_thread(self._on_connect_result, True, cfg, username, "", "")

    def _on_connect_result(
        self,
        ok: bool,
        cfg: ProxyConfig,
        username: str,
        err_title: str,
        err_body: str,
    ) -> None:
        self._connecting = False
        status = self.query_one("#conn_status", Label)
        status.update("")
        status.display = False
        if not ok:
            self.show_toast(err_title, err_body, kind="error")
            return

        app_state: Any = self.app
        app_state.current_user = username
        self.app.push_screen(ClientScreen(config=cfg, current_user=username))


class ClientScreen(BaseTUIScreen):
    """Real Client workspace connected to a specific server URL and path."""

    SCREEN_COMMANDS = [
        CommandSpec("/help", "Mostrar comandos disponibles del cliente", aliases=("help", "?")),
        CommandSpec("/chat", "Abrir salas de chat (o 1)", aliases=("1", "chat")),
        CommandSpec("/ai", "Abrir asistente de IA (o 2)", aliases=("2", "ai")),
        CommandSpec(
            "/info", "Ver estado de conexión y cabeceras del proxy (o 3)", aliases=("3", "info")
        ),
        CommandSpec(
            "/disconnect", "Desconectar y editar servidor (o 4)", aliases=("4", "disconnect")
        ),
        CommandSpec("/clear", "Limpiar consola de salida", aliases=("clear", "cls")),
        CommandSpec("/back", "Volver a la pantalla de conexión", aliases=("back", "exit", "quit")),
    ]

    BINDINGS = [
        Binding("1", "open_chat", "Chat", show=False),
        Binding("2", "open_ai", "AI", show=False),
        Binding("3", "check_connection", "Info", show=False),
        Binding("4", "disconnect", "Disconnect", show=False),
        Binding("ctrl+l", "clear_log", "Clear", show=False),
        Binding("escape", "disconnect", "Disconnect", show=False),
    ]

    def __init__(self, config: ProxyConfig, current_user: str = "marcos") -> None:
        super().__init__(config=config)
        self.current_user = current_user.strip().lower() or "marcos"
        self.add_class("client-screen")

    def compose(self) -> ComposeResult:
        yield self.compose_header(
            f"GATEWAY • {self.config.full_https_url}",
            f"user: {self.current_user}",
            meta_id="client_user_meta",
        )
        yield Static(
            f"[bold {COLOR_PRIMARY}]CONEXIÓN ACTIVA[/]\n"
            f"[dim {COLOR_MUTED}]Servidor: {escape(self.config.full_https_url)}  •  Path: {escape(self.config.base_path or '/')}[/]",
            classes="main-hero",
        )
        with Horizontal(id="main_workspace"):
            with Vertical(id="main_menu_list"):
                for shortcut, title, desc, action_name in CLIENT_CARDS:
                    yield MenuCard(shortcut, title, desc, action_name)
            with Vertical(id="main_output_container"):
                with Horizontal(classes="log-panel-header"):
                    yield Label("CONSOLA DE CONEXIÓN", classes="log-panel-title")
                    yield Label(
                        "CONECTADO  •  [Ctrl+L] Limpiar",
                        id="client_log_badge",
                        classes="log-panel-badge",
                    )
                yield RichLog(
                    classes="tui-log",
                    id="client_log",
                    wrap=True,
                    min_width=20,
                    highlight=False,
                    markup=True,
                    auto_scroll=True,
                )
        yield self.compose_bottom_panel(
            placeholder="Seleccioná [1-4], clickeá una tarjeta o escribí /chat, /ai, /info, /disconnect...",
            status_text=" [1] Chat  •  [2] AI  •  [3] Info  •  [4 / Esc] Desconectar",
            compact_status_text=" [1] Chat  •  [2] AI  •  [3] Info  •  [4/Esc] Salir",
            input_id="client_input",
            status_id="client_status",
        )

    def on_responsive_resize(self, width: int, height: int) -> None:
        full_sub = (
            f"Servidor: {escape(self.config.full_https_url)}  •  "
            f"Path: {escape(self.config.base_path or '/')}"
        )
        self.sync_dashboard_hero(
            self,
            title="CONEXIÓN ACTIVA",
            full_subtitle=full_sub,
            compact_subtitle=escape(self.config.full_https_url),
            esc_label="Desconectar",
            width=width,
            height=height,
        )

    def on_mount(self) -> None:
        super().on_mount()
        self.query_one(Input).focus()
        log = self.query_one(RichLog)
        log.write(format_status_ok(f"Conectado a {self.config.full_https_url}"))
        log.write(
            f"[{COLOR_FOREGROUND}]Usuario: {escape(self.current_user)}  •  "
            f"WSS: {escape(self.config.wss_url)}{escape(self.config.base_path)}  •  "
            f"Country: {escape(self.config.country_code or 'default')}[/]"
        )

    def on_screen_resume(self) -> None:
        app_user = getattr(self.app, "current_user", None)
        if app_user:
            self.current_user = str(app_user)
            self.query_one("#client_user_meta", Label).update(f"user: {self.current_user}")
        self.query_one(Input).focus()

    def action_clear_log(self) -> None:
        self.query_one(RichLog).clear()

    def action_open_chat(self) -> None:
        self.app.push_screen(InboxScreen(current_user=self.current_user, config=self.config))

    def action_open_ai(self) -> None:
        self.app.push_screen(AIScreen(config=self.config))

    def action_disconnect(self) -> None:
        if len(self.app.screen_stack) > 1:
            self.app.pop_screen()
        else:
            self.app.exit()

    @work(thread=True)
    def action_check_connection(self) -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#client_status", Label)
        self.app.call_from_thread(status.update, " [•] Verificando conexión con el servidor...")
        self.app.call_from_thread(log.write, format_section_header("Estado de Conexión"))

        chat_res = self.api_get("/api/chat/health", timeout=6)
        ai_res = self.api_get("/api/ai/info", timeout=6)
        if chat_res is None or ai_res is None:
            self.app.call_from_thread(
                log.write, format_status_err(f"Sin respuesta desde {self.config.full_https_url}")
            )
            self.app.call_from_thread(status.update, " Desconectado / sin respuesta.")
            return

        if chat_res.status_code == 200 and ai_res.status_code == 200:
            meta = self.client.safe_json(ai_res).get("proxy_metadata", {})
            cfg = self.client.safe_json(ai_res).get("configuration", {})
            self.app.call_from_thread(
                log.write, format_status_ok(f"Gateway activo en {self.config.full_https_url}")
            )
            self.app.call_from_thread(
                log.write,
                f"[{COLOR_FOREGROUND}]IP vista por upstream: {escape(str(meta.get('client_ip', '?')))}  •  "
                f"Proto: {escape(str(meta.get('forwarded_proto', '?')))}  •  "
                f"Country: {escape(str(meta.get('country', '?')))}  •  "
                f"AI: {escape(str(cfg.get('provider', '?')))}/{escape(str(cfg.get('default_model', '?')))}[/]",
            )
            self.app.call_from_thread(status.update, " Conexión saludable.")
        else:
            for svc_name, res in (("chat-service", chat_res), ("ai-service", ai_res)):
                if res.status_code == 200:
                    self.app.call_from_thread(
                        log.write, format_status_ok(f"{svc_name}: operativo (200 OK)")
                    )
                else:
                    title, detail = ProxyClient.describe_error(res, context=svc_name)
                    self.app.call_from_thread(
                        log.write, format_status_err(f"{svc_name}: {title} — {detail}")
                    )
            self.app.call_from_thread(status.update, " Error parcial o servicio caído.")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        raw_text = event.value.strip()
        if not raw_text:
            return

        event.input.value = ""
        self.record_input_history(raw_text)
        if self.handle_common_command(raw_text):
            return

        parts = raw_text.lstrip("/").split()
        if not parts:
            self.show_help()
            return
        cmd = parts[0].lower()

        if cmd in ("1", "chat"):
            self.action_open_chat()
        elif cmd in ("2", "ai"):
            self.action_open_ai()
        elif cmd in ("3", "info", "status"):
            self.action_check_connection()
        elif cmd in ("4", "disconnect", "back", "exit", "quit", "q"):
            self.action_disconnect()
        else:
            self.query_one(RichLog).write(
                format_system_event(
                    f"Comando desconocido '{escape(raw_text)}'. Escribí /help o seleccioná [1-4]."
                )
            )
