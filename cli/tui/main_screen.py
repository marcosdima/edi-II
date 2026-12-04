import subprocess
import threading
import time
from collections.abc import Callable

from rich.markup import escape
from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Input, Label, RichLog, Static

from ..config import ProxyConfig, parse_simulate_args
from ..tester import ProxyTester
from .ai_screen import AIScreen
from .base_screen import BaseTUIScreen, CommandSpec
from .copy_bar import CopyCommandBar
from .inbox_screen import InboxScreen
from .step_loader import TestStepLoader
from .theme import (
    COLOR_ERROR,
    COLOR_FOREGROUND,
    COLOR_INFO,
    COLOR_MUTED,
    COLOR_PRIMARY,
    COLOR_SUCCESS,
    COLOR_WARNING,
    format_container_ps_output,
    format_docker_compose_output,
    format_log_line,
    format_nginx_audit_lines,
    format_section_header,
    format_status_err,
    format_status_ok,
    format_system_event,
    parse_nginx_filter,
)

DASHBOARD_CARDS: list[tuple[str, str, str, str]] = [
    ("1", "SALAS DE CHAT", "Mensajería multiusuario y directivas", "action_open_chat"),
    ("2", "ASISTENTE IA", "Groq LLM y modo fallback offline", "action_open_ai"),
    ("3", "SEGURIDAD", "GeoIP, cabeceras y Rate Limiting (429)", "action_run_security"),
    ("4", "REGISTROS NGINX", "Últimas conexiones e intentos", "action_view_audit"),
    ("5", "CONTENEDORES", "Estado y salud de Docker Compose", "action_view_containers"),
    ("6", "SUITE DE TESTS", "5 pruebas del proxy paso a paso", "action_run_tests"),
]


class MenuCard(Static):
    """Clickable compact dashboard card matching the InboxScreen card aesthetic."""

    def __init__(
        self,
        shortcut: str,
        title: str,
        description: str,
        action_name: str,
        *,
        id: str | None = None,
        extra_classes: str = "",
    ) -> None:
        self.shortcut = shortcut
        self.card_title = title
        self.description = description
        self.action_name = action_name
        classes = f"conv-card menu-card {extra_classes}".strip()
        super().__init__(self._format_content(title, description), id=id, classes=classes)

    def _format_content(self, title: str, description: str) -> str:
        return (
            f"[bold {COLOR_PRIMARY}][{self.shortcut}][/] "
            f"[bold {COLOR_FOREGROUND}]{escape(title)}[/]\n"
            f"[dim {COLOR_MUTED}]{escape(description)}[/]"
        )

    def set_content(self, title: str, description: str, *, active: bool = False) -> None:
        """Update card title, description, and active highlight state."""
        self.card_title = title
        self.description = description
        self.set_class(active, "menu-card-active")
        self.update(self._format_content(title, description))

    def on_click(self) -> None:
        """Trigger the card's associated screen action on mouse click."""
        handler: Callable[[], None] | None = getattr(self.screen, self.action_name, None)
        if callable(handler):
            handler()


class MainScreen(BaseTUIScreen):
    """Main dashboard menu screen unified with the dark minimalist aesthetic."""

    SCREEN_COMMANDS = [
        CommandSpec("/help", "Mostrar comandos disponibles", aliases=("help", "?")),
        CommandSpec("/chat", "Abrir bandeja de chat multiusuario (o 1)", aliases=("1", "chat")),
        CommandSpec("/ai", "Abrir asistente de IA (o 2)", aliases=("2", "ai")),
        CommandSpec("/security", "Ejecutar pruebas de seguridad (o 3)", aliases=("3", "security")),
        CommandSpec(
            "/headers",
            "Inspeccionar cabeceras del proxy y upstream",
            args="[país]",
            aliases=("headers", "proxy", "inspect"),
        ),
        CommandSpec(
            "/simulate",
            "Simular bloqueos y carga (geo, ip, ddos, all)",
            args="[geo|ip|ddos|all] [país]",
            aliases=("simulate", "attack"),
        ),
        CommandSpec(
            "/nginx",
            "Ver conexiones en Nginx (sin /health; o: all, health, 403, 429, texto)",
            args="[filtro|all]",
            aliases=("4", "nginx", "audit"),
        ),
        CommandSpec("/status", "Ver contenedores Docker (o 5)", aliases=("5", "status", "ps")),
        CommandSpec(
            "/test",
            "Ejecutar 5 pruebas del proxy paso a paso (o 6)",
            aliases=("6", "test", "tests"),
        ),
        CommandSpec("/clear", "Limpiar consola de salida", aliases=("clear", "cls")),
        CommandSpec("/exit", "Salir de la aplicación", aliases=("exit", "quit", "q")),
    ]

    BINDINGS = [
        Binding("1", "open_chat", "Chat", show=False),
        Binding("2", "open_ai", "AI", show=False),
        Binding("3", "run_security", "Security", show=False),
        Binding("4", "view_audit", "Nginx", show=False),
        Binding("5", "view_containers", "Containers", show=False),
        Binding("6", "run_tests", "Test", show=False),
        Binding("ctrl+l", "clear_log", "Clear", show=False),
        Binding("ctrl+y", "copy_command", "Copy Cmd", show=False),
        Binding("escape", "exit_app", "Exit", show=False),
        Binding("ctrl+q", "exit_app", "Quit", show=False),
    ]

    def __init__(self, config: ProxyConfig | None = None) -> None:
        super().__init__(config=config)
        self.tester = ProxyTester(config=self.config, output=self._emit_tester_line)
        self._step_lock = threading.Lock()
        self._step_event = threading.Event()
        self._cancel_event = threading.Event()
        self._waiting_for_step = False
        self._step_cancelled = False
        self._tests_running = False
        self._buffering_step = False
        self._step_buffer: list[str] = []
        self._step_started_at = 0.0

    def _safe_ui(self, callback: object, *args: object) -> None:
        """Schedule a main-thread UI callback safely from a worker thread."""
        if not self.is_mounted or not callable(callback):
            return
        try:
            self.app.call_from_thread(callback, *args)
        except RuntimeError:
            pass

    def _ui_write_log(self, markup: str) -> None:
        if self.is_mounted:
            self.query_one(RichLog).write(markup)

    def _ui_set_badge(self, text: str, color: str = COLOR_MUTED) -> None:
        if self.is_mounted:
            self.query_one("#main_log_badge", Label).update(f"[{color}]{escape(text)}[/]")

    def _ui_set_status(self, text: str) -> None:
        if self.is_mounted:
            self.query_one("#main_status", Label).update(text)

    def _ui_focus_input(self) -> None:
        if self.is_mounted:
            self.query_one(Input).focus()

    def _ui_step_start(self, idx: int, total: int, name: str) -> None:
        if not self.is_mounted:
            return
        self.query_one("#main_copy_bar", CopyCommandBar).clear_command()
        self.query_one("#main_step_loader", TestStepLoader).start_step(idx, total, name)
        self._ui_set_badge(f"TEST {idx}/{total}...", COLOR_INFO)
        self._ui_set_status(f" [•] Ejecutando test {idx}/{total}: {name}...")

    def _ui_step_finish(self, passed: bool) -> None:
        if self.is_mounted:
            self.query_one("#main_step_loader", TestStepLoader).finish_step(passed)

    def _ui_hide_loader(self) -> None:
        if self.is_mounted:
            self.query_one("#main_step_loader", TestStepLoader).hide_loader()

    def _ui_set_copy_cmd(self, cmd: str) -> None:
        if self.is_mounted:
            self.query_one("#main_copy_bar", CopyCommandBar).set_command(cmd)

    def _cancel_pending_step(self) -> None:
        with self._step_lock:
            self._step_cancelled = True
            self._cancel_event.set()
            self._step_event.set()

    def _emit_tester_line(self, line: str) -> None:
        """Route ProxyTester output safely into the RichLog from worker threads."""
        if line.strip().startswith("Probar manual:"):
            cmd = line.partition(":")[2].strip()
            if cmd:
                self._safe_ui(self._ui_set_copy_cmd, cmd)
            return
        if self._buffering_step:
            self._step_buffer.append(line)
            return
        self._safe_ui(self._ui_write_log, format_log_line(line))

    def _set_log_badge(self, text: str, color: str = COLOR_MUTED) -> None:
        self._safe_ui(self._ui_set_badge, text, color)

    def compose(self) -> ComposeResult:
        yield self.compose_header("SISTEMAS OPERATIVOS • FINAL EDI II", "Proxy Reverso - Nginx")
        yield Static(
            f"[bold {COLOR_PRIMARY}]GATEWAY PROXY REVERSO[/]\n"
            f"[dim {COLOR_MUTED}]Seleccioná una tarjeta o escribí un comando  •  Escribí / para ver opciones[/]",
            classes="main-hero",
        )
        with Horizontal(id="main_workspace"):
            with Vertical(id="main_menu_list"):
                for shortcut, title, desc, action_name in DASHBOARD_CARDS:
                    yield MenuCard(shortcut, title, desc, action_name)
            with Vertical(id="main_output_container"):
                with Horizontal(classes="log-panel-header"):
                    yield Label("CONSOLA DE LOGS", classes="log-panel-title")
                    yield Label(
                        "LISTO  •  [Ctrl+L] Limpiar", id="main_log_badge", classes="log-panel-badge"
                    )
                yield TestStepLoader(id="main_step_loader")
                yield RichLog(
                    classes="tui-log",
                    id="main_log",
                    wrap=True,
                    min_width=20,
                    highlight=False,
                    markup=True,
                    auto_scroll=True,
                )
                yield CopyCommandBar(id="main_copy_bar")
        yield self.compose_bottom_panel(
            placeholder="Seleccioná [1-6], clickeá una tarjeta o escribí /help, /headers, /simulate...",
            status_text=" [1-6] Módulos  •  Escribí / para comandos  •  [Ctrl+L] Limpiar  •  [Esc] Salir",
            compact_status_text=" [1-6] Módulos  •  / Comandos  •  [Ctrl+L] Limpiar  •  [Esc] Salir",
            input_id="main_input",
            status_id="main_status",
        )

    def on_responsive_resize(self, width: int, height: int) -> None:
        self.sync_dashboard_hero(
            self,
            title="GATEWAY PROXY REVERSO",
            full_subtitle="Seleccioná una tarjeta o escribí un comando  •  Escribí / para ver opciones",
            compact_subtitle="Seleccioná una tarjeta o escribí /",
            esc_label="Salir",
            width=width,
            height=height,
        )

    def on_mount(self) -> None:
        super().on_mount()
        self.query_one(Input).focus()

    def action_clear_log(self) -> None:
        """Clear only the isolated output log block."""
        self.query_one(RichLog).clear()
        self.query_one("#main_copy_bar", CopyCommandBar).clear_command()
        self.query_one("#main_step_loader", TestStepLoader).hide_loader()

    def action_copy_command(self) -> None:
        """Copy active manual test command to clipboard."""
        bar = self.query_one("#main_copy_bar", CopyCommandBar)
        if bar.command:
            bar.copy_now()

    def action_open_chat(self) -> None:
        user = getattr(self.app, "current_user", "marcos")
        self.app.push_screen(InboxScreen(current_user=user, config=self.config))

    def action_open_ai(self) -> None:
        self.app.push_screen(AIScreen(config=self.config))

    @work(thread=True)
    def action_run_security(self) -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#main_status", Label)
        self._set_log_badge("SEGURIDAD...", COLOR_INFO)
        self.app.call_from_thread(
            status.update, " [•] Ejecutando pruebas de seguridad contra el proxy..."
        )
        self.app.call_from_thread(
            log.write, format_section_header("Suite de Verificación de Seguridad")
        )

        try:
            h_ok = self.tester.test_security_headers()
            a_ok = self.tester.test_access_control()
            r_ok = self.tester.test_rate_limiting()
            ok = h_ok and a_ok and r_ok
            if ok:
                self.app.call_from_thread(
                    log.write,
                    format_status_ok("Todas las pruebas de seguridad pasaron correctamente."),
                )
            else:
                self.app.call_from_thread(
                    log.write, format_status_err("Algunas pruebas de seguridad fallaron.")
                )
            self._set_log_badge(
                "PASÓ  •  [Ctrl+L] Limpiar" if ok else "FALLÓ  •  [Ctrl+L] Limpiar",
                COLOR_SUCCESS if ok else COLOR_ERROR,
            )
        except Exception as err:
            self.app.call_from_thread(
                log.write, format_system_event(f"Error en pruebas de seguridad: {escape(str(err))}")
            )
            self._set_log_badge("ERROR  •  [Ctrl+L] Limpiar", COLOR_ERROR)

        self.app.call_from_thread(status.update, " Pruebas de seguridad finalizadas. Listo.")

    def _run_docker_command(
        self,
        header: str,
        args: list[str],
        mode: str = "compose",
        *,
        nginx_filter: str = "",
    ) -> None:
        """Execute a docker compose subcommand and stream its formatted output to the log."""
        log = self.query_one(RichLog)
        self._set_log_badge("EJECUTANDO...", COLOR_INFO)
        self.app.call_from_thread(log.write, format_section_header(header))
        try:
            res = subprocess.run(
                ["docker", "compose", *args],
                capture_output=True,
                text=True,
                check=False,
            )
            output = "\n".join(part for part in (res.stdout.strip(), res.stderr.strip()) if part)
            if mode == "ps":
                formatted = format_container_ps_output(output)
            elif mode == "audit":
                exclude_health, query, _ = parse_nginx_filter(nginx_filter)
                formatted = format_nginx_audit_lines(
                    output, limit=10, exclude_health=exclude_health, query=query
                )
            else:
                formatted = format_docker_compose_output(output)
            if mode == "audit" and self.is_mounted:
                self._cancel_event.wait(timeout=0.35)
            for line in formatted:
                if not self.is_mounted or (mode == "audit" and self._cancel_event.is_set()):
                    return
                self.app.call_from_thread(log.write, line)
                if mode == "audit" and line.strip():
                    self._cancel_event.wait(timeout=0.035)
            self._set_log_badge(
                "OK  •  [Ctrl+L] Limpiar" if res.returncode == 0 else "ERROR  •  [Ctrl+L] Limpiar",
                COLOR_SUCCESS if res.returncode == 0 else COLOR_ERROR,
            )
        except Exception as err:
            self.app.call_from_thread(
                log.write, format_system_event(f"Error de comando: {escape(str(err))}")
            )
            self._set_log_badge("ERROR  •  [Ctrl+L] Limpiar", COLOR_ERROR)

    @work(thread=True)
    def action_view_audit(self, raw_filter: str = "") -> None:
        _, _, filter_label = parse_nginx_filter(raw_filter)
        self._run_docker_command(
            f"Últimos Registros de Nginx ({filter_label})",
            ["logs", "--tail=300", "reverse-proxy"],
            mode="audit",
            nginx_filter=raw_filter,
        )

    @work(thread=True)
    def action_view_containers(self) -> None:
        self._run_docker_command(
            "Docker Container Status",
            ["ps", "--format", "json"],
            mode="ps",
        )

    def _on_test_step_start(self, idx: int, total: int, name: str) -> None:
        """Start the animated loader and buffer lines for an ordered reveal."""
        self._step_buffer = []
        self._buffering_step = True
        self._step_started_at = time.perf_counter()
        self._safe_ui(self._ui_step_start, idx, total, name)

    def _on_test_step_end(
        self, idx: int, total: int, _name: str, passed: bool, manual_cmd: str
    ) -> None:
        """Ensure a smooth loading beat, then reveal the step output in order."""
        elapsed = time.perf_counter() - self._step_started_at
        remaining = 0.35 - elapsed
        if remaining > 0 and not self._cancel_event.is_set():
            self._cancel_event.wait(timeout=remaining)

        self._buffering_step = False
        buffered = list(self._step_buffer)
        self._step_buffer = []

        if not self.is_mounted or self._cancel_event.is_set():
            return

        self._safe_ui(self._ui_step_finish, passed)
        non_empty = [line for line in buffered if line.strip()]
        stagger = min(0.022, 0.24 / max(len(non_empty), 1))
        for line in buffered:
            if not self.is_mounted or self._cancel_event.is_set():
                return
            self._safe_ui(self._ui_write_log, format_log_line(line))
            if line.strip() and stagger > 0:
                self._cancel_event.wait(timeout=stagger)

        if manual_cmd and self.is_mounted and not self._cancel_event.is_set():
            self._safe_ui(self._ui_set_copy_cmd, manual_cmd)

    def _wait_for_next_step(self, current_idx: int, total: int, next_name: str) -> bool:
        """Pause the test suite worker until the user presses Enter or cancels."""
        with self._step_lock:
            if not self.is_mounted or self._step_cancelled or self._cancel_event.is_set():
                return False
            self._step_event.clear()
            self._waiting_for_step = True

        if current_idx >= total:
            log_prompt = (
                f"\n[bold {COLOR_WARNING}]⏸  Paso {current_idx}/{total} finalizado — "
                f"Presioná [Enter] para ver {escape(next_name)} (o 'q' para cancelar)[/]"
            )
            badge_text = f"PAUSADO ({current_idx}/{total})  •  [Enter] Resumen"
            status_text = f" ⏸ Presioná [Enter] para ver {next_name}  •  [q] Cancelar"
        else:
            log_prompt = (
                f"\n[bold {COLOR_WARNING}]⏸  Paso {current_idx}/{total} finalizado — "
                f"Presioná [Enter] para continuar a {current_idx + 1}/{total}: {escape(next_name)} "
                f"(o 'q' para cancelar)[/]"
            )
            badge_text = f"PAUSADO ({current_idx}/{total})  •  [Enter] Avanzar"
            status_text = (
                f" ⏸ Presioná [Enter] para seguir ({current_idx + 1}/{total}: {next_name})  "
                "•  [q] Cancelar"
            )

        self._safe_ui(self._ui_write_log, log_prompt)
        self._set_log_badge(badge_text, COLOR_WARNING)
        self._safe_ui(self._ui_set_status, status_text)
        self._safe_ui(self._ui_focus_input)
        self._step_event.wait()
        with self._step_lock:
            self._waiting_for_step = False
            return not (self._step_cancelled or self._cancel_event.is_set())

    @work(thread=True)
    def action_run_tests(self) -> None:
        with self._step_lock:
            if self._tests_running:
                return
            self._tests_running = True
            self._step_cancelled = False
            self._cancel_event.clear()

        self._set_log_badge("TEST 1/5...", COLOR_INFO)
        self._safe_ui(self._ui_set_status, " [•] Ejecutando 5 tests del proxy paso a paso...")
        self._safe_ui(
            self._ui_write_log,
            format_section_header("Ejecutando 5 Pruebas de Verificación del Proxy"),
        )

        try:
            all_ok = self.tester.run_all(
                step_wait=self._wait_for_next_step,
                on_step_start=self._on_test_step_start,
                on_step_end=self._on_test_step_end,
            )
            if not self.is_mounted:
                return
            if self._step_cancelled or self._cancel_event.is_set():
                self._set_log_badge("CANCELADO  •  [Ctrl+L] Limpiar", COLOR_WARNING)
                self._safe_ui(self._ui_hide_loader)
            else:
                self._safe_ui(
                    self._ui_write_log,
                    format_status_ok("Las 5 pruebas del proxy pasaron correctamente.")
                    if all_ok
                    else format_status_err("Algunas pruebas fallaron."),
                )
                self._set_log_badge(
                    "5/5 OK  •  [Ctrl+L] Limpiar" if all_ok else "FALLÓ  •  [Ctrl+L] Limpiar",
                    COLOR_SUCCESS if all_ok else COLOR_ERROR,
                )
        except Exception as err:
            self._safe_ui(
                self._ui_write_log,
                format_system_event(f"Error en suite de tests: {escape(str(err))}"),
            )
            self._safe_ui(self._ui_hide_loader)
            self._set_log_badge("ERROR  •  [Ctrl+L] Limpiar", COLOR_ERROR)
        finally:
            with self._step_lock:
                self._tests_running = False
                self._waiting_for_step = False
                self._buffering_step = False
                self._step_buffer = []

        self._safe_ui(self._ui_set_status, " Tests finalizados. Listo.")

    @work(thread=True)
    def action_inspect_headers(self, country: str = "AR") -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#main_status", Label)
        self._set_log_badge("CABECERAS...", COLOR_INFO)
        self.app.call_from_thread(
            status.update, " [•] Inspeccionando cabeceras del proxy y upstream..."
        )
        self.app.call_from_thread(
            log.write, format_section_header("Inspector de Cabeceras del Reverse Proxy")
        )
        try:
            ok, lines = self.tester.inspect_proxy_headers(country=country)
            for line in lines:
                self.app.call_from_thread(log.write, format_log_line(line))
            if ok:
                self.app.call_from_thread(
                    log.write, format_status_ok("Inspección de cabeceras completada.")
                )
            else:
                self.app.call_from_thread(
                    log.write, format_status_err("Falló la inspección de cabeceras.")
                )
            self._set_log_badge(
                "OK  •  [Ctrl+L] Limpiar" if ok else "ERROR  •  [Ctrl+L] Limpiar",
                COLOR_SUCCESS if ok else COLOR_ERROR,
            )
        except Exception as err:
            self.app.call_from_thread(
                log.write, format_system_event(f"Error en inspección: {escape(str(err))}")
            )
            self._set_log_badge("ERROR  •  [Ctrl+L] Limpiar", COLOR_ERROR)
        self.app.call_from_thread(status.update, " Inspección de cabeceras finalizada. Listo.")

    @work(thread=True)
    def action_simulate_attack(self, mode: str = "all", country: str = "KP") -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#main_status", Label)
        self._set_log_badge(f"SIMULAR ({mode.upper()})...", COLOR_INFO)
        self.app.call_from_thread(status.update, f" [•] Ejecutando simulación ({mode})...")
        self.app.call_from_thread(
            log.write, format_section_header(f"Simulador Interactivo ({mode.upper()})")
        )
        try:
            ok, lines = self.tester.simulate_attack(mode=mode, country=country)
            for line in lines:
                self.app.call_from_thread(log.write, format_log_line(line))
            if ok:
                self.app.call_from_thread(
                    log.write,
                    format_status_ok(
                        "Simulación completada (escribí /nginx para ver los registros)."
                    ),
                )
            else:
                self.app.call_from_thread(
                    log.write, format_status_err("La simulación terminó con advertencias/errores.")
                )
            self._set_log_badge(
                "OK  •  [Ctrl+L] Limpiar" if ok else "ALERTA  •  [Ctrl+L] Limpiar",
                COLOR_SUCCESS if ok else COLOR_ERROR,
            )
        except Exception as err:
            self.app.call_from_thread(
                log.write, format_system_event(f"Error en simulación: {escape(str(err))}")
            )
            self._set_log_badge("ERROR  •  [Ctrl+L] Limpiar", COLOR_ERROR)
        self.app.call_from_thread(status.update, " Simulación finalizada. Listo.")

    def on_unmount(self) -> None:
        self._cancel_pending_step()

    def action_exit_app(self) -> None:
        self._cancel_pending_step()
        self.app.exit()

    def on_key(self, event: events.Key) -> None:
        """Allow Enter to advance paused tests even if Input lost focus."""
        if (
            self._waiting_for_step
            and event.key == "enter"
            and not isinstance(self.app.focused, Input)
        ):
            self._step_event.set()
            event.stop()
            return
        super().on_key(event)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        raw_text = event.value.strip()
        if self._waiting_for_step:
            event.input.value = ""
            if raw_text.lower() in ("q", "quit", "cancel", "/cancel", "exit", "stop"):
                self._cancel_pending_step()
            else:
                self._step_event.set()
            return

        if self._tests_running and raw_text.lower() in ("q", "quit", "cancel", "/cancel", "stop"):
            event.input.value = ""
            self._cancel_pending_step()
            return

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
        elif cmd in ("3", "security"):
            self.action_run_security()
        elif cmd in ("headers", "proxy", "inspect"):
            country = parts[1] if len(parts) > 1 else "AR"
            self.action_inspect_headers(country=country)
        elif cmd in ("simulate", "attack"):
            mode, country = parse_simulate_args(parts[1:])
            self.action_simulate_attack(mode=mode, country=country)
        elif cmd in ("4", "nginx", "audit"):
            self.action_view_audit(" ".join(parts[1:]).strip())
        elif cmd in ("5", "status", "ps", "containers"):
            self.action_view_containers()
        elif cmd in ("6", "test", "tests"):
            self.action_run_tests()
        elif cmd in ("exit", "quit", "q"):
            self.action_exit_app()
        else:
            log = self.query_one(RichLog)
            log.write(
                format_system_event(
                    f"Comando desconocido '{escape(raw_text)}'. Escribí /help o elegí [1-6]."
                )
            )
