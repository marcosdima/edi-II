"""Dedicated Client connection screen and connected Client workspace."""

import json
import re
from pathlib import Path
from typing import Any

import requests
from rich.markup import escape
from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Input, Label, RichLog, Select, Static

from ..client import ProxyClient
from ..config import (
    ProxyConfig,
    build_proxy_config_from_inputs,
    get_ngrok_domains,
    get_proxy_config,
    is_reserved_chat_username,
    normalize_ngrok_url,
)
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
    ("Ngrok del .env (NGROK_DOMAINS)", "ngrok_env"),
    ("Ngrok — 3 palabras", "ngrok_words"),
    ("Ngrok — Alfanumérico (5 partes)", "ngrok_id"),
    ("Texto plano (URL / Host)", "custom"),
]

NGROK_DOMAIN_OPTIONS: list[tuple[str, str]] = [
    (".ngrok-free.dev", "ngrok-free.dev"),
    (".ngrok-free.app", "ngrok-free.app"),
]


def _local_default_url() -> str:
    """Return the local HTTPS URL for the configured local proxy port."""
    env_cfg = get_proxy_config()
    return (
        "https://localhost"
        if env_cfg.https_port == 443
        else f"https://localhost:{env_cfg.https_port}"
    )


def _env_ngrok_options() -> list[tuple[str, str]]:
    """Return (label, https_url) options from NGROK_DOMAINS / NGROK_DOMAIN in .env."""
    options: list[tuple[str, str]] = []
    for raw in get_ngrok_domains():
        url = normalize_ngrok_url(raw)
        if not url:
            continue
        label = url.removeprefix("https://").removeprefix("http://").rstrip("/")
        options.append((label, url))
    return options


def _env_ngrok_url() -> str:
    """Resolve default ngrok URL from NGROK_DOMAINS / NGROK_DOMAIN, or '' if unset."""
    options = _env_ngrok_options()
    return options[0][1] if options else ""


def _strip_ngrok_domain(raw_value: str) -> str:
    """Extract the bare ngrok subdomain/ID from a URL or host string."""
    val = raw_value.strip()
    if "://" in val:
        val = val.split("://", 1)[1]
    val = val.split("/", 1)[0]
    for sfx in (".ngrok-free.dev", ".ngrok-free.app", ".ngrok.app", ".ngrok.dev", ".ngrok.io"):
        if sfx in val.lower():
            val = val[: val.lower().index(sfx)]
            break
    return val


def _normalize_saved_mode(raw_mode: str, saved_url: str = "", saved_parts: str = "") -> str:
    """Normalize persisted connection mode names (including legacy formats)."""
    mode = raw_mode.strip().lower()
    if mode in ("localhost", "ngrok_env", "ngrok_words", "ngrok_id", "custom"):
        return mode
    if mode in ("ngrok", "ngrok_dev", "ngrok_app"):
        if saved_parts == "5" or sum(1 for p in split_ngrok_id(saved_url) if p) >= 4:
            return "ngrok_id"
        return "ngrok_words"
    return ""


def _infer_connection_mode(https_url: str) -> str:
    """Infer initial connection mode from a ProxyConfig URL."""
    lower = https_url.strip().lower()
    if "ngrok" in lower:
        parts = [p for p in split_ngrok_id(https_url) if p]
        return "ngrok_id" if len(parts) >= 4 else "ngrok_words"
    if not lower or "localhost" in lower or "127.0.0.1" in lower:
        return "localhost"
    return "custom"


def _infer_ngrok_domain(https_url: str) -> str:
    """Infer ngrok domain suffix from a ProxyConfig URL."""
    return "ngrok-free.app" if ".ngrok-free.app" in https_url.lower() else "ngrok-free.dev"


def resolve_server_url(raw_url: str, mode: str, ngrok_domain: str = "ngrok-free.dev") -> str:
    """Expand ngrok IDs/subdomains into full HTTPS URLs while keeping full URLs intact."""
    val = raw_url.strip()
    if mode == "ngrok_env":
        if not val:
            return _env_ngrok_url()
        if "://" in val:
            return val
        cleaned = val.strip("/")
        if "." in cleaned:
            return f"https://{cleaned}"
        return f"https://{cleaned}.ngrok-free.app"
    if not val or mode not in ("ngrok_words", "ngrok_id", "ngrok", "ngrok_dev", "ngrok_app"):
        return val
    if "://" in val:
        return val
    cleaned = val.strip("/")
    if "." in cleaned:
        return f"https://{cleaned}"
    if mode == "ngrok_app":
        suffix = "ngrok-free.app"
    elif mode == "ngrok_dev":
        suffix = "ngrok-free.dev"
    else:
        suffix = ngrok_domain.strip().lstrip(".") or "ngrok-free.dev"
    return f"https://{cleaned}.{suffix}"


def split_ngrok_id(raw_value: str) -> list[str]:
    """Split an ngrok subdomain or full URL into 5 segment strings."""
    val = _strip_ngrok_domain(raw_value)
    parts = [p.strip() for p in val.split("-") if p.strip()]
    return (parts + ["", "", "", "", ""])[:5]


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
            if k in ("mode", "ngrok_domain", "ngrok_parts", "url", "user", "country")
            and isinstance(v, str)
        }
    except (OSError, ValueError):
        return {}


def save_last_connection(
    *, mode: str, ngrok_domain: str, url: str, user: str, country: str
) -> None:
    """Persist the last used client connection form values to disk."""
    if not url.strip():
        return
    try:
        LAST_CONNECT_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "mode": mode,
            "ngrok_domain": ngrok_domain,
            "url": url.strip(),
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
    ("5", "VERIFICAR TLS", "Probar validación estricta del certificado", "action_verify_tls"),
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
            saved_mode = _normalize_saved_mode(
                self._saved_form.get("mode", "localhost"),
                saved_url,
                self._saved_form.get("ngrok_parts", ""),
            ) or _infer_connection_mode(saved_url)
            saved_domain = self._saved_form.get("ngrok_domain", "ngrok-free.dev")
            if saved_mode == "ngrok_env":
                resolved = _env_ngrok_url() or resolve_server_url(
                    saved_url, "ngrok_env", saved_domain
                )
            else:
                resolved = resolve_server_url(saved_url, saved_mode, saved_domain)
            if resolved:
                initial_cfg = build_proxy_config_from_inputs(
                    resolved,
                    "/",
                    self._saved_form.get("country", "AR"),
                )
            else:
                initial_cfg = _default_local_config()
        super().__init__(config=initial_cfg)
        self._connecting = False
        self._syncing_ngrok = False
        self._active_mode = "localhost"
        self._mode_urls: dict[str, str] = {
            "localhost": _local_default_url(),
            "ngrok_env": _env_ngrok_url(),
            "ngrok_words": "",
            "ngrok_id": "",
            "custom": "",
        }

    def compose(self) -> ComposeResult:
        app_user = str(
            self._saved_form.get("user") or getattr(self.app, "current_user", "marcos") or "marcos"
        )
        raw_country = self._saved_form.get("country") or self.config.country_code
        default_country = (
            raw_country if raw_country in {code for _, code in COUNTRY_OPTIONS} else "AR"
        )
        saved_url = self._saved_form.get("url", "").strip()
        normalized_saved_mode = _normalize_saved_mode(
            self._saved_form.get("mode", ""),
            saved_url,
            self._saved_form.get("ngrok_parts", ""),
        )
        default_mode = normalized_saved_mode or _infer_connection_mode(self.config.https_url)
        self._active_mode = default_mode

        valid_domains = {val for _, val in NGROK_DOMAIN_OPTIONS}
        saved_domain = self._saved_form.get("ngrok_domain", "")
        default_domain = (
            saved_domain
            if saved_domain in valid_domains
            else _infer_ngrok_domain(self.config.https_url)
        )

        if default_mode == "ngrok_env":
            env_urls = {url for _, url in _env_ngrok_options()}
            normalized_saved = normalize_ngrok_url(saved_url) if saved_url else ""
            default_url_value = (
                normalized_saved if normalized_saved in env_urls else _env_ngrok_url()
            )
        elif default_mode in ("ngrok_words", "ngrok_id"):
            default_url_value = _strip_ngrok_domain(saved_url or self.config.https_url)
        elif default_mode == "localhost":
            default_url_value = saved_url or _local_default_url()
        else:
            default_url_value = saved_url or self.config.https_url
        self._mode_urls[default_mode] = default_url_value

        env_options = _env_ngrok_options()
        env_urls = {url for _, url in env_options}
        env_select_options = env_options or [("Sin NGROK_DOMAINS en .env", "")]
        default_env_choice = (
            default_url_value
            if default_mode == "ngrok_env" and default_url_value in env_urls
            else env_select_options[0][1]
        )
        is_segmented = default_mode in ("ngrok_words", "ngrok_id")
        parts_count = 5 if default_mode == "ngrok_id" else 3
        initial_parts = split_ngrok_id(default_url_value) if is_segmented else ["", "", "", "", ""]
        with Vertical(id="connect_wrapper"):
            with Vertical(id="connect_panel"):
                yield Label("CONECTAR AL SERVIDOR", classes="modal-title")
                yield Label(
                    "Elegí cómo conectarte: Localhost, Ngrok (.env / 3 palabras / ID) o Texto plano.",
                    classes="modal-hint",
                )

                with Horizontal(classes="connect-row"):
                    with Vertical(classes="connect-col-wide"):
                        yield Label("Destino", classes="modal-label")
                        yield Select(
                            CONNECTION_MODE_OPTIONS,
                            value=default_mode,
                            allow_blank=False,
                            id="conn_mode",
                        )
                    with Vertical(id="conn_domain_col", classes="connect-col-narrow"):
                        yield Label("Dominio ngrok", classes="modal-label")
                        yield Select(
                            NGROK_DOMAIN_OPTIONS,
                            value=default_domain,
                            allow_blank=False,
                            id="conn_ngrok_domain",
                        )
                    with Vertical(id="conn_env_col", classes="connect-col-env"):
                        yield Label("Dominio (.env)", classes="modal-label")
                        yield Select(
                            env_select_options,
                            value=default_env_choice,
                            allow_blank=False,
                            id="conn_env_domain",
                        )

                yield Label(
                    "Subdominio ngrok" if is_segmented else "URL / Host del servidor",
                    id="conn_url_label",
                    classes="modal-label",
                )
                yield Input(
                    value=default_url_value,
                    placeholder="ej. https://localhost",
                    classes="tui-input",
                    id="conn_url",
                )
                with Horizontal(id="ngrok_parts_row"):
                    for part_idx in range(5):
                        ph = (
                            f"palabra {part_idx + 1}"
                            if parts_count == 3
                            else ("xxxx" if part_idx == 0 else "xxx")
                        )
                        yield Input(
                            value=initial_parts[part_idx],
                            placeholder=ph,
                            classes="tui-input ngrok-part-input",
                            id=f"ngrok_part_{part_idx}",
                        )
                        if part_idx < 4:
                            yield Label("-", id=f"ngrok_sep_{part_idx}", classes="ngrok-sep")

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
        self._apply_mode_ui(self._selected_mode(), focus_input=True)
        self._refresh_preview()

    def _selected_mode(self) -> str:
        mode_val = self.query_one("#conn_mode", Select).value
        return str(mode_val).strip().lower() if isinstance(mode_val, str) else "localhost"

    def _parts_count_for_mode(self, mode: str | None = None) -> int:
        active = mode or self._selected_mode()
        return 5 if active == "ngrok_id" else 3

    def _ngrok_parts_inputs(self) -> list[Input]:
        return [self.query_one(f"#ngrok_part_{i}", Input) for i in range(5)]

    def _apply_ngrok_parts_visibility(self, count: int) -> None:
        for idx in range(5):
            inp = self.query_one(f"#ngrok_part_{idx}", Input)
            inp.display = idx < count
            if count == 3:
                inp.placeholder = f"palabra {idx + 1}"
            else:
                inp.placeholder = "xxxx" if idx == 0 else "xxx"
        for sep_idx in range(4):
            self.query_one(f"#ngrok_sep_{sep_idx}", Label).display = sep_idx < (count - 1)

    def _set_ngrok_parts(self, parts: list[str]) -> None:
        self._syncing_ngrok = True
        try:
            for idx, inp in enumerate(self._ngrok_parts_inputs()):
                inp.value = parts[idx] if idx < len(parts) else ""
        finally:
            self._syncing_ngrok = False

    def _sync_url_from_ngrok_parts(self) -> None:
        mode = self._selected_mode()
        count = self._parts_count_for_mode(mode)
        joined = "-".join(
            inp.value.strip() for inp in self._ngrok_parts_inputs()[:count] if inp.value.strip()
        )
        self._syncing_ngrok = True
        try:
            self.query_one("#conn_url", Input).value = joined
            self._mode_urls[mode] = joined
        finally:
            self._syncing_ngrok = False

    def _selected_ngrok_domain(self) -> str:
        val = self.query_one("#conn_ngrok_domain", Select).value
        return str(val).strip() if isinstance(val, str) else "ngrok-free.dev"

    def _apply_mode_ui(self, mode: str, *, focus_input: bool = True) -> None:
        url_label = self.query_one("#conn_url_label", Label)
        url_input = self.query_one("#conn_url", Input)
        parts_row = self.query_one("#ngrok_parts_row", Horizontal)
        domain_col = self.query_one("#conn_domain_col", Vertical)
        env_col = self.query_one("#conn_env_col", Vertical)

        if self._active_mode != mode:
            self._mode_urls[self._active_mode] = url_input.value.strip()
            self._active_mode = mode

        if mode in ("ngrok_words", "ngrok_id"):
            count = self._parts_count_for_mode(mode)
            url_label.update(
                "Subdominio ngrok (3 palabras)"
                if mode == "ngrok_words"
                else "Subdominio ngrok (ID alfanumérico de 5 partes)"
            )
            url_input.display = False
            parts_row.display = True
            domain_col.display = True
            env_col.display = False
            self._apply_ngrok_parts_visibility(count)
            saved_val = self._mode_urls.get(mode, "")
            parts = split_ngrok_id(saved_val) if saved_val else ["", "", "", "", ""]
            self._set_ngrok_parts(parts[:count] + [""] * (5 - count))
            self._sync_url_from_ngrok_parts()
            if focus_input:
                self.query_one("#ngrok_part_0", Input).focus()
            return

        parts_row.display = False
        domain_col.display = False
        url_input.display = True

        self._syncing_ngrok = True
        try:
            if mode == "localhost":
                env_col.display = False
                url_label.update("URL local")
                url_input.placeholder = "ej. https://localhost"
                url_input.value = self._mode_urls.get("localhost") or _local_default_url()
            elif mode == "ngrok_env":
                env_options = _env_ngrok_options()
                env_col.display = bool(env_options)
                url_label.update("Link ngrok desde .env (NGROK_DOMAINS)")
                url_input.placeholder = "Definí NGROK_DOMAINS en .env (ej. mi-app.ngrok-free.app)"
                if env_options:
                    env_select = self.query_one("#conn_env_domain", Select)
                    env_select.set_options(env_options)
                    env_urls = {url for _, url in env_options}
                    saved_env_url = normalize_ngrok_url(self._mode_urls.get("ngrok_env", ""))
                    chosen = saved_env_url if saved_env_url in env_urls else env_options[0][1]
                    env_select.value = chosen
                    url_input.value = chosen
                else:
                    url_input.value = self._mode_urls.get("ngrok_env", "")
            else:
                env_col.display = False
                url_label.update("URL / Host en texto plano")
                url_input.placeholder = "ej. https://mi-servidor.com:8443 o 192.168.1.50:8443"
                url_input.value = self._mode_urls.get("custom", "")
            self._mode_urls[mode] = url_input.value.strip()
        finally:
            self._syncing_ngrok = False

        if focus_input:
            url_input.focus()

    def _build_config_from_form(self) -> tuple[ProxyConfig, str]:
        mode = self._selected_mode()
        ngrok_domain = self._selected_ngrok_domain()
        raw_url = self.query_one("#conn_url", Input).value.strip()
        server_url = resolve_server_url(raw_url, mode, ngrok_domain)
        username = self.query_one("#conn_user", Input).value.strip().lower()
        country_val = self.query_one("#conn_country", Select).value
        country = str(country_val).strip().upper() if isinstance(country_val, str) else "AR"
        cfg = build_proxy_config_from_inputs(
            server_url=server_url,
            base_path="/",
            country_code=country,
        )
        return cfg, username

    def _refresh_preview(self) -> None:
        mode = self._selected_mode()
        raw_url = self.query_one("#conn_url", Input).value.strip()
        if not raw_url:
            hints = {
                "ngrok_env": "definí NGROK_DOMAINS en .env",
                "ngrok_words": "ingresá las 3 palabras de ngrok",
                "ngrok_id": "ingresá las 5 partes del ID ngrok",
                "localhost": "ingresá la URL local",
                "custom": "ingresá URL o host en texto plano",
            }
            self.query_one("#conn_preview", Label).update(
                f"Destino: ({hints.get(mode, 'ingresá URL/host')})"
            )
            return
        cfg, _ = self._build_config_from_form()
        self.query_one("#conn_preview", Label).update(
            f"Destino: {cfg.full_https_url}/api/...  (País: {cfg.country_code})"
        )

    def on_input_changed(self, event: Input.Changed) -> None:
        if self._syncing_ngrok:
            return
        input_id = event.input.id or ""
        if input_id.startswith("ngrok_part_"):
            idx = int(input_id.rsplit("_", 1)[1])
            val = event.value
            count = self._parts_count_for_mode()
            max_idx = count - 1
            if "-" in val or "://" in val or ".ngrok" in val:
                if val.endswith("-") and val.count("-") == 1 and "://" not in val:
                    self._syncing_ngrok = True
                    try:
                        event.input.value = val[:-1]
                    finally:
                        self._syncing_ngrok = False
                    self._sync_url_from_ngrok_parts()
                    self._refresh_preview()
                    if idx < max_idx:
                        self.query_one(f"#ngrok_part_{idx + 1}", Input).focus()
                    return
                if ".ngrok-free.app" in val.lower():
                    self._syncing_ngrok = True
                    try:
                        self.query_one("#conn_ngrok_domain", Select).value = "ngrok-free.app"
                    finally:
                        self._syncing_ngrok = False
                elif ".ngrok-free.dev" in val.lower():
                    self._syncing_ngrok = True
                    try:
                        self.query_one("#conn_ngrok_domain", Select).value = "ngrok-free.dev"
                    finally:
                        self._syncing_ngrok = False
                parts = split_ngrok_id(val)[:count]
                non_empty = [p for p in parts if p]
                self._set_ngrok_parts(parts + [""] * (5 - len(parts)))
                self._sync_url_from_ngrok_parts()
                self._refresh_preview()
                next_idx = min(max_idx, len(non_empty))
                self.query_one(f"#ngrok_part_{next_idx}", Input).focus()
                return
            self._sync_url_from_ngrok_parts()
            self._refresh_preview()
        elif input_id == "conn_url":
            mode = self._selected_mode()
            self._mode_urls[mode] = event.value.strip()
            if mode in ("ngrok_words", "ngrok_id"):
                count = self._parts_count_for_mode(mode)
                parts = split_ngrok_id(event.value)[:count]
                self._set_ngrok_parts(parts + [""] * (5 - len(parts)))
            self._refresh_preview()
        else:
            super().on_input_changed(event)

    def on_key(self, event: events.Key) -> None:
        focused = self.app.focused
        if isinstance(focused, Input) and (focused.id or "").startswith("ngrok_part_"):
            idx = int((focused.id or "0").rsplit("_", 1)[1])
            max_idx = self._parts_count_for_mode() - 1
            if event.character in ("-", " ", "."):
                event.prevent_default()
                event.stop()
                if idx < max_idx:
                    self.query_one(f"#ngrok_part_{idx + 1}", Input).focus()
                return
            if event.key == "backspace" and focused.value == "" and idx > 0:
                event.prevent_default()
                event.stop()
                self.query_one(f"#ngrok_part_{idx - 1}", Input).focus()
                return
            if event.key == "left" and focused.cursor_position == 0 and idx > 0:
                event.prevent_default()
                event.stop()
                self.query_one(f"#ngrok_part_{idx - 1}", Input).focus()
                return
            if (
                event.key == "right"
                and focused.cursor_position >= len(focused.value)
                and idx < max_idx
            ):
                event.prevent_default()
                event.stop()
                self.query_one(f"#ngrok_part_{idx + 1}", Input).focus()
                return
        super().on_key(event)

    def on_select_changed(self, event: Select.Changed) -> None:
        if self._syncing_ngrok:
            return
        if event.select.id == "conn_mode":
            self._apply_mode_ui(self._selected_mode())
            self._refresh_preview()
        elif event.select.id == "conn_env_domain":
            if self._selected_mode() != "ngrok_env":
                return
            chosen = str(event.value or "").strip()
            self._syncing_ngrok = True
            try:
                self.query_one("#conn_url", Input).value = chosen
            finally:
                self._syncing_ngrok = False
            self._mode_urls["ngrok_env"] = chosen
            self._refresh_preview()
        elif event.select.id in ("conn_ngrok_domain", "conn_country"):
            self._refresh_preview()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        input_id = event.input.id or ""
        if input_id in ("conn_url", "conn_user") or input_id.startswith("ngrok_part_"):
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
            ngrok_domain = self._selected_ngrok_domain()
            raw_url = self.query_one("#conn_url", Input).value.strip()
            username = self.query_one("#conn_user", Input).value.strip().lower()
            country_val = self.query_one("#conn_country", Select).value
            country = str(country_val).strip().upper() if isinstance(country_val, str) else "AR"
            save_last_connection(
                mode=mode,
                ngrok_domain=ngrok_domain,
                url=raw_url,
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
        mode = self._selected_mode()
        if mode in ("ngrok_words", "ngrok_id"):
            count = self._parts_count_for_mode(mode)
            part_inputs = self._ngrok_parts_inputs()[:count]
            for inp in part_inputs:
                if not inp.value.strip():
                    status.update("")
                    status.display = False
                    label = (
                        "las 3 palabras del subdominio ngrok"
                        if mode == "ngrok_words"
                        else "las 5 partes del ID alfanumérico de ngrok"
                    )
                    self.show_toast(
                        "Subdominio incompleto",
                        f"Completá {label} antes de conectar.",
                        kind="error",
                    )
                    inp.focus()
                    return
            self._sync_url_from_ngrok_parts()

        raw_url = self.query_one("#conn_url", Input).value.strip()
        raw_user = self.query_one("#conn_user", Input).value.strip().lower()

        if not raw_url:
            status.update("")
            status.display = False
            if mode == "ngrok_env":
                self.show_toast(
                    "NGROK_DOMAINS no configurado",
                    "Definí NGROK_DOMAINS en .env o ingresá la URL manualmente.",
                    kind="error",
                )
            else:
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
        if is_reserved_chat_username(raw_user):
            status.update("")
            status.display = False
            self.show_toast(
                "Usuario reservado",
                f"El usuario '{raw_user}' está reservado para el sistema/IA y no puede iniciar sesión.",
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
        CommandSpec(
            "/tls",
            "Probar la validación estricta del certificado TLS (o 5)",
            aliases=("5", "tls", "verify-tls"),
        ),
        CommandSpec("/clear", "Limpiar consola de salida", aliases=("clear", "cls")),
        CommandSpec("/back", "Volver a la pantalla de conexión", aliases=("back", "exit", "quit")),
    ]

    BINDINGS = [
        Binding("1", "open_chat", "Chat", show=False),
        Binding("2", "open_ai", "AI", show=False),
        Binding("3", "check_connection", "Info", show=False),
        Binding("4", "disconnect", "Disconnect", show=False),
        Binding("5", "verify_tls", "TLS", show=False),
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
            f"usuario: {self.current_user}",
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
                    yield MenuCard(
                        shortcut,
                        title,
                        desc,
                        action_name,
                        id=f"client_card_{shortcut}",
                    )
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
            placeholder="Seleccioná [1-5], clickeá una tarjeta o escribí /chat, /ai, /info, /tls...",
            status_text=" [1] Chat  •  [2] AI  •  [3] Info  •  [4] Desconectar  •  [5] Verificar TLS",
            compact_status_text=" [1] Chat  •  [2] AI  •  [3] Info  •  [4] Salir  •  [5] TLS",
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
        log.write(
            format_status_ok(
                f"Conectado a {self.config.full_https_url} (certificado no verificado)"
            )
        )
        log.write(
            f"[{COLOR_FOREGROUND}]Usuario: {escape(self.current_user)}  •  "
            f"WSS: {escape(self.config.wss_url)}{escape(self.config.base_path)}  •  "
            f"Country: {escape(self.config.country_code or 'default')}[/]"
        )
        log.write(format_system_event("Usá [5] VERIFICAR TLS para probar la validación estricta."))

    def on_screen_resume(self) -> None:
        app_user = getattr(self.app, "current_user", None)
        if app_user:
            self.current_user = str(app_user)
            self.query_one("#client_user_meta", Label).update(f"usuario: {self.current_user}")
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
    def action_verify_tls(self) -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#client_status", Label)
        self.app.call_from_thread(
            status.update, " [•] Probando certificado con validación TLS estricta..."
        )
        self.app.call_from_thread(
            log.write, format_section_header("Validación estricta del certificado TLS")
        )

        try:
            response = ProxyClient(self.config).get_verified("/", timeout=6)
        except requests.exceptions.SSLError as exc:
            is_certificate_error = "CERTIFICATE_VERIFY_FAILED" in str(exc).upper()
            error_title = (
                "Certificado rechazado por la validación TLS"
                if is_certificate_error
                else "Error durante la negociación TLS"
            )
            self.app.call_from_thread(
                log.write,
                format_status_err(f"{error_title}: {exc}"),
            )
            status_message = (
                " Validación TLS rechazada."
                if is_certificate_error
                else " Error en la negociación TLS."
            )
            self.app.call_from_thread(status.update, status_message)
            return
        except requests.RequestException as exc:
            self.app.call_from_thread(
                log.write,
                format_status_err(f"No se pudo completar la prueba TLS: {exc}"),
            )
            self.app.call_from_thread(status.update, " Error al probar la conexión TLS.")
            return

        self.app.call_from_thread(
            log.write,
            format_status_ok(
                f"Certificado TLS verificado; el servidor respondió HTTP {response.status_code}."
            ),
        )
        self.app.call_from_thread(status.update, " Certificado TLS verificado.")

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
        elif cmd in ("5", "tls", "verify-tls"):
            self.action_verify_tls()
        else:
            self.query_one(RichLog).write(
                format_system_event(
                    f"Comando desconocido '{escape(raw_text)}'. Escribí /help o seleccioná [1-5]."
                )
            )
