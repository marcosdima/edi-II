from typing import Any

import requests
from rich.markup import escape
from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Input, Label, RichLog

from ..config import ProxyConfig
from .base_screen import BaseTUIScreen, CommandSpec
from .theme import (
    COLOR_DIM,
    COLOR_MUTED,
    COLOR_PRIMARY,
    COLOR_TEXT,
    format_system_event,
    render_ai_markdown,
)


class AIScreen(BaseTUIScreen):
    """Interactive AI completion screen with non-blocking workers and monochrome formatting."""

    SCREEN_COMMANDS = [
        CommandSpec("/help", "Mostrar comandos disponibles", aliases=("help", "?")),
        CommandSpec("/model", "Cambiar modelo LLM activo (o reset)", args="<nombre>"),
        CommandSpec("/temp", "Configurar temperatura de respuesta", args="<0.0-2.0>"),
        CommandSpec("/sys", "Definir system prompt (vacío para resetear)", args="<prompt>"),
        CommandSpec("/info", "Ver proveedor de IA y metadatos del proxy", aliases=("info",)),
        CommandSpec(
            "/raw",
            "Alternar respuestas entre Markdown y .md crudo (Ctrl+T)",
            aliases=("raw", "md", "/md"),
        ),
        CommandSpec("/clear", "Limpiar historial de pantalla", aliases=("clear", "cls")),
        CommandSpec("/back", "Volver al menú anterior", aliases=("/exit", "/quit")),
    ]

    BINDINGS = [
        Binding("escape", "exit_ai", "Back", show=False),
        Binding("ctrl+l", "clear_log", "Clear", show=False),
        Binding("ctrl+t", "toggle_raw_md", "Raw MD", show=False),
    ]

    def __init__(self, config: ProxyConfig | None = None) -> None:
        super().__init__(config=config)
        self.provider = "unknown"
        self.default_model = "loading..."
        self.current_model: str | None = None
        self.temperature: float = 0.7
        self.system_prompt: str | None = None
        self.raw_ai_markdown: bool = False
        self._history_entries: list[tuple[str, str, str]] = []

    def get_active_model(self) -> str:
        return self.current_model or self.default_model

    def compose(self) -> ComposeResult:
        yield self.compose_header(
            "ASISTENTE DE IA",
            f"modelo: {self.get_active_model()}",
            meta_id="ai_meta",
        )
        yield self.compose_log_body("ai_log")
        yield self.compose_bottom_panel(
            placeholder="Escribí tu consulta o /help, /model <nombre>, /temp <0.0-2.0>, /sys <prompt>...",
            status_text=" Escribí / para comandos  •  [Ctrl+T] .md crudo  •  [Esc] Volver  •  [Ctrl+L] Limpiar",
            compact_status_text=" / Cmds  •  [Ctrl+T] .md  •  [Esc] Volver",
            input_id="ai_input",
            status_id="ai_status",
        )

    def on_mount(self) -> None:
        super().on_mount()
        self.query_one(Input).focus()
        self.fetch_info()

    @work(thread=True)
    def fetch_info(self) -> None:
        res = self.api_get("/api/ai/info")
        log = self.query_one(RichLog)
        if res and res.status_code == 200:
            data = self.client.safe_json(res)
            cfg = data.get("configuration", {})
            self.provider = cfg.get("provider", "unknown")
            self.default_model = cfg.get("default_model", "unknown")
            key_ok = cfg.get("api_key_configured", False)
            self.app.call_from_thread(self._on_info_loaded, key_ok)
        else:
            self.app.call_from_thread(
                log.write,
                format_system_event("Aviso: no se pudo contactar al servicio de IA en el proxy."),
            )

    def _on_info_loaded(self, key_ok: bool) -> None:
        self.query_one("#ai_meta", Label).update(f"modelo: {self.get_active_model()}")
        log = self.query_one(RichLog)
        log.write(f"[bold {COLOR_PRIMARY}]Servicio de IA activo[/]")
        log.write(
            f"[dim {COLOR_MUTED}]Proveedor: {self.provider}  •  Modelo: {self.get_active_model()}  •  API Key: {'Configurada' if key_ok else 'Modo fallback'}[/]\n"
        )

    def action_exit_ai(self) -> None:
        self.app.pop_screen()

    def action_clear_log(self) -> None:
        self._history_entries.clear()
        self.query_one(RichLog).clear()

    def _render_ai_reply(self, log: RichLog, reply: str, tag: str) -> None:
        if self.raw_ai_markdown:
            log.write(f"[dim {COLOR_MUTED}](.md crudo)[/]")
            log.write(Text(reply or "(sin contenido)", style=COLOR_TEXT))
        else:
            log.write(render_ai_markdown(reply))
        log.write(f"  {tag}")

    def action_toggle_raw_md(self) -> None:
        """Toggle AI replies between rendered Markdown and raw .md source."""
        self.raw_ai_markdown = not self.raw_ai_markdown
        log = self.query_one(RichLog)
        log.clear()
        for kind, primary, secondary in self._history_entries:
            if kind == "prompt":
                log.write(f"\n[bold {COLOR_PRIMARY}]>>> {escape(primary)}[/]")
            else:
                self._render_ai_reply(log, primary, secondary)
        mode_label = ".md crudo ACTIVADO" if self.raw_ai_markdown else "Markdown renderizado"
        self.query_one("#ai_status", Label).update(
            f" Vista: {mode_label}  •  [Ctrl+T / /raw] Alternar"
        )

    @work(thread=True)
    def query_ai_worker(self, payload: dict[str, Any]) -> None:
        res = self.api_post("/api/ai/generate", payload, timeout=60)
        self.app.call_from_thread(self._handle_ai_response, res)

    def _handle_ai_response(self, res: requests.Response | None) -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#ai_status", Label)

        if not res:
            log.write(format_system_event("Error de red al conectar con el reverse proxy."))
            status.update(" [!] Falló la conexión.")
            return

        if res.status_code == 200:
            data = self.client.safe_json(res)
            resp = data.get("response", {})
            reply = str(resp.get("reply") or "").strip()
            latency = resp.get("latency_ms", 0.0)
            is_fallback = resp.get("is_fallback", False)

            tag = (
                f"[dim {COLOR_DIM}](fallback offline)[/]"
                if is_fallback
                else f"[dim {COLOR_DIM}]({latency} ms)[/]"
            )
            self._history_entries.append(("reply", reply, tag))
            self._render_ai_reply(log, reply, tag)
            status.update(" [Esc] Volver  •  [Ctrl+T] .md crudo  •  Listo")
        elif res.status_code == 429:
            log.write(format_system_event("HTTP 429: Límite de tasa excedido en Nginx."))
            status.update(" [!] Límite de tasa excedido (429).")
        else:
            log.write(format_system_event(f"Error {res.status_code}: {escape(res.text)}"))
            status.update(" [!] Error en la consulta.")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        if not text:
            return

        event.input.value = ""
        self.record_input_history(text)
        log = self.query_one(RichLog)

        if self.handle_common_command(text):
            return
        cmd_lower = text.split()[0].lower()
        if cmd_lower == "/model":
            parts = text.split(maxsplit=1)
            if len(parts) > 1 and parts[1].strip() != "reset":
                self.current_model = parts[1].strip()
                log.write(format_system_event(f"Modelo activo: '{self.current_model}'"))
            else:
                self.current_model = None
                log.write(format_system_event(f"Modelo restablecido a '{self.default_model}'"))
            self.query_one("#ai_meta", Label).update(f"modelo: {self.get_active_model()}")
            return
        elif cmd_lower == "/temp":
            parts = text.split()
            if len(parts) > 1:
                try:
                    val = float(parts[1])
                    if not 0.0 <= val <= 2.0:
                        log.write(format_system_event("La temperatura debe estar entre 0.0 y 2.0."))
                    else:
                        self.temperature = val
                        log.write(format_system_event(f"Temperatura fijada en {self.temperature}"))
                except ValueError:
                    log.write(format_system_event("Temperatura inválida."))
            else:
                log.write(format_system_event(f"Temperatura actual: {self.temperature}"))
            return
        elif cmd_lower == "/sys":
            parts = text.split(maxsplit=1)
            arg = parts[1].strip() if len(parts) > 1 else ""
            if not arg or arg.lower() in ("reset", "clear", "none"):
                self.system_prompt = None
            else:
                self.system_prompt = arg
            log.write(format_system_event(f"System prompt: {self.system_prompt or 'Por defecto'}"))
            return
        elif text.lower() in ("/info", "info"):
            self.fetch_info()
            return
        elif cmd_lower in ("/raw", "raw", "/md", "md"):
            self.action_toggle_raw_md()
            return
        elif text.startswith("/"):
            log.write(
                format_system_event(
                    f"Comando desconocido '{escape(text.split()[0])}'. Escribí /help para ver opciones."
                )
            )
            return

        # Regular AI Query (non-blocking worker)
        self._history_entries.append(("prompt", text, ""))
        log.write(f"\n[bold {COLOR_PRIMARY}]>>> {escape(text)}[/]")
        status = self.query_one("#ai_status", Label)
        status.update(" [•] Consultando modelo de IA a través del Reverse Proxy...")

        payload: dict[str, Any] = {
            "prompt": text,
            "temperature": self.temperature,
        }
        if self.current_model:
            payload["model"] = self.current_model
        if self.system_prompt:
            payload["system_prompt"] = self.system_prompt

        self.query_ai_worker(payload)
