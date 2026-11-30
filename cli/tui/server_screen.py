"""Dedicated Server view to start/manage Docker, Nginx, and proxy diagnostics."""

import threading
import time

from rich.markup import escape
from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Input, Label, RichLog, Static

from ..config import ProxyConfig, parse_simulate_args
from ..manager import DockerManager
from ..tester import ProxyTester
from .base_screen import BaseTUIScreen, CommandSpec
from .copy_bar import CopyCommandBar
from .main_screen import MenuCard
from .step_loader import TestStepLoader
from .theme import (
    COLOR_ERROR,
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
)

SERVER_CARDS: list[tuple[str, str, str, str]] = [
    ("1", "INICIAR STACK", "docker compose up -d", "action_start_stack"),
    ("2", "RECONSTRUIR", "docker compose up -d --build", "action_rebuild_stack"),
    ("3", "DETENER STACK", "docker compose down", "action_stop_stack"),
    ("4", "CONTENEDORES", "Estado y salud del stack", "action_view_containers"),
    ("5", "LOGS AUDITORÍA", "Tráfico Nginx, TLS y códigos HTTP", "action_view_audit"),
    ("6", "SUITE DE TESTS", "7 pruebas paso a paso (red, API y seguridad)", "action_run_tests"),
]


class ServerScreen(BaseTUIScreen):
    """Server operations screen managing Docker Compose, Nginx, and security checks."""

    SCREEN_COMMANDS = [
        CommandSpec("/help", "Mostrar comandos disponibles del servidor", aliases=("help", "?")),
        CommandSpec("/up", "Iniciar Docker, Nginx y servicios (o 1)", aliases=("1", "up")),
        CommandSpec(
            "/rebuild", "Reconstruir imágenes e iniciar stack (o 2)", aliases=("2", "rebuild")
        ),
        CommandSpec("/down", "Detener y eliminar contenedores (o 3)", aliases=("3", "down")),
        CommandSpec(
            "/status", "Ver estado de los contenedores Docker (o 4)", aliases=("4", "status", "ps")
        ),
        CommandSpec(
            "/audit", "Ver últimos logs de auditoría de Nginx (o 5)", aliases=("5", "audit")
        ),
        CommandSpec(
            "/test",
            "Ejecutar 7 pruebas del proxy y seguridad paso a paso (o 6)",
            aliases=("6", "test", "tests"),
        ),
        CommandSpec(
            "/stop",
            "Detener un servicio (chat-service, ai-service) o todo el stack",
            args="[servicio]",
            aliases=("stop",),
        ),
        CommandSpec(
            "/start",
            "Iniciar un servicio detenido o todo el stack",
            args="[servicio]",
            aliases=("start",),
        ),
        CommandSpec("/restart", "Reiniciar el stack o un servicio", args="[servicio]"),
        CommandSpec(
            "/health", "Verificar salud de Gateway, chat e IA (502/200)", aliases=("health",)
        ),
        CommandSpec("/logs", "Ver logs de contenedores", args="[servicio]"),
        CommandSpec("/security", "Ejecutar solo pruebas de seguridad", aliases=("security",)),
        CommandSpec(
            "/headers",
            "Inspeccionar cabeceras TLS, proxy y upstream",
            args="[país]",
            aliases=("headers", "inspect"),
        ),
        CommandSpec(
            "/simulate",
            "Simular bloqueos y carga (geo, ip, ddos, payload, all)",
            args="[geo|ip|ddos|payload|all] [país]",
            aliases=("simulate", "attack"),
        ),
        CommandSpec("/clear", "Limpiar consola de logs", aliases=("clear", "cls")),
        CommandSpec("/back", "Volver a la selección de rol", aliases=("back", "exit", "quit")),
    ]

    BINDINGS = [
        Binding("1", "start_stack", "Start", show=False),
        Binding("2", "rebuild_stack", "Rebuild", show=False),
        Binding("3", "stop_stack", "Stop", show=False),
        Binding("4", "view_containers", "Containers", show=False),
        Binding("5", "view_audit", "Audit", show=False),
        Binding("6", "run_tests", "Tests", show=False),
        Binding("ctrl+l", "clear_log", "Clear", show=False),
        Binding("escape", "go_back", "Back", show=False),
    ]

    def __init__(self, config: ProxyConfig | None = None, auto_start: bool = True) -> None:
        super().__init__(config=config)
        self.auto_start = auto_start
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
            self.query_one("#server_log_badge", Label).update(f"[{color}]{escape(text)}[/]")

    def _ui_set_status(self, text: str) -> None:
        if self.is_mounted:
            self.query_one("#server_status", Label).update(text)

    def _ui_focus_input(self) -> None:
        if self.is_mounted:
            self.query_one(Input).focus()

    def _ui_step_start(self, idx: int, total: int, name: str) -> None:
        if not self.is_mounted:
            return
        self.query_one("#server_copy_bar", CopyCommandBar).clear_command()
        self.query_one("#server_step_loader", TestStepLoader).start_step(idx, total, name)
        self._ui_set_badge(f"TEST {idx}/{total}...", COLOR_INFO)
        self._ui_set_status(f" [•] Ejecutando test {idx}/{total}: {name}...")

    def _ui_step_finish(self, passed: bool) -> None:
        if self.is_mounted:
            self.query_one("#server_step_loader", TestStepLoader).finish_step(passed)

    def _ui_hide_loader(self) -> None:
        if self.is_mounted:
            self.query_one("#server_step_loader", TestStepLoader).hide_loader()

    def _ui_set_copy_cmd(self, cmd: str) -> None:
        if self.is_mounted:
            self.query_one("#server_copy_bar", CopyCommandBar).set_command(cmd)

    def _emit_tester_line(self, line: str) -> None:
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
        yield self.compose_header(
            "DOCKER & NGINX GATEWAY",
            f"gateway: {self.config.full_https_url}",
        )
        yield Static(
            f"[bold {COLOR_PRIMARY}]CONTROL DEL SERVIDOR[/]\n"
            f"[dim {COLOR_MUTED}]Gestioná Docker, Nginx y pruebas del reverse proxy  •  [Esc] Volver[/]",
            classes="main-hero",
        )
        with Horizontal(id="main_workspace"):
            with Vertical(id="main_menu_list"):
                for shortcut, title, desc, action_name in SERVER_CARDS:
                    yield MenuCard(shortcut, title, desc, action_name)
            with Vertical(id="main_output_container"):
                with Horizontal(classes="log-panel-header"):
                    yield Label("CONSOLA DE LOGS", classes="log-panel-title")
                    yield Label(
                        "LISTO  •  [Ctrl+L] Limpiar",
                        id="server_log_badge",
                        classes="log-panel-badge",
                    )
                yield TestStepLoader(id="server_step_loader")
                yield RichLog(
                    classes="tui-log",
                    id="server_log",
                    wrap=True,
                    min_width=20,
                    highlight=False,
                    markup=True,
                    auto_scroll=True,
                )
                yield CopyCommandBar(id="server_copy_bar")
        yield self.compose_bottom_panel(
            placeholder="Seleccioná [1-6], clickeá una tarjeta o escribí /test, /audit, /headers, /simulate...",
            status_text=" [1-6] Acciones Servidor  •  Escribí / para comandos  •  [Ctrl+L] Limpiar  •  [Esc] Volver",
            input_id="server_input",
            status_id="server_status",
        )

    def on_mount(self) -> None:
        self.query_one(Input).focus()
        log = self.query_one(RichLog)
        if self.auto_start:
            log.write(
                format_system_event("Iniciando stack Docker (Nginx, chat-service, ai-service)...")
            )
            self.action_start_stack()
        else:
            log.write(format_system_event("Servidor listo. Seleccioná una acción o escribí /up."))

    def action_clear_log(self) -> None:
        self.query_one(RichLog).clear()
        self.query_one("#server_copy_bar", CopyCommandBar).clear_command()
        self.query_one("#server_step_loader", TestStepLoader).hide_loader()

    def _cancel_pending_step(self) -> None:
        with self._step_lock:
            self._step_cancelled = True
            self._cancel_event.set()
            self._step_event.set()

    def on_unmount(self) -> None:
        self._cancel_pending_step()

    def action_go_back(self) -> None:
        self._cancel_pending_step()
        if len(self.app.screen_stack) > 1:
            self.app.pop_screen()
        else:
            self.app.exit()

    def _run_compose(
        self,
        header: str,
        args: list[str],
        *,
        status_running: str,
        status_done: str,
        mode: str = "compose",
    ) -> int:
        log = self.query_one(RichLog)
        status = self.query_one("#server_status", Label)
        self._set_log_badge("EJECUTANDO...", COLOR_INFO)
        self.app.call_from_thread(status.update, f" [•] {status_running}")
        self.app.call_from_thread(log.write, format_section_header(header))
        proc = DockerManager.run_compose_cmd(args, capture_output=True)
        combined = "\n".join(part for part in (proc.stdout.strip(), proc.stderr.strip()) if part)

        if mode == "ps":
            formatted_lines = format_container_ps_output(combined)
        elif mode == "audit":
            formatted_lines = format_nginx_audit_lines(combined)
        else:
            formatted_lines = format_docker_compose_output(combined)

        for formatted in formatted_lines:
            self.app.call_from_thread(log.write, formatted)

        if proc.returncode == 0:
            self.app.call_from_thread(log.write, format_status_ok(status_done))
            self._set_log_badge("OK  •  [Ctrl+L] Limpiar", COLOR_SUCCESS)
        else:
            self.app.call_from_thread(
                log.write,
                format_status_err(f"Error ejecutando docker compose (código {proc.returncode})."),
            )
            self._set_log_badge(f"ERROR ({proc.returncode})  •  [Ctrl+L] Limpiar", COLOR_ERROR)
        self.app.call_from_thread(status.update, f" {status_done}  •  [Esc] Volver")
        return proc.returncode

    @work(thread=True)
    def action_start_stack(self) -> None:
        rc = self._run_compose(
            "Levantando Docker, Nginx y microservicios (up -d)",
            ["up", "-d"],
            status_running="Levantando contenedores Docker...",
            status_done=f"Servidor activo en {self.config.full_https_url}",
        )
        if rc == 0:
            self._run_compose(
                "Estado actual de contenedores",
                ["ps", "--format", "json"],
                status_running="Verificando estado...",
                status_done="Contenedores verificados.",
                mode="ps",
            )

    @work(thread=True)
    def action_rebuild_stack(self) -> None:
        rc = self._run_compose(
            "Reconstruyendo imágenes y levantando stack (up -d --build)",
            ["up", "-d", "--build"],
            status_running="Construyendo y levantando contenedores...",
            status_done=f"Stack reconstruido en {self.config.full_https_url}",
        )
        if rc == 0:
            self._run_compose(
                "Estado actual de contenedores",
                ["ps", "--format", "json"],
                status_running="Verificando estado...",
                status_done="Contenedores verificados.",
                mode="ps",
            )

    @work(thread=True)
    def action_stop_stack(self) -> None:
        self._run_compose(
            "Deteniendo stack Docker (down)",
            ["down"],
            status_running="Deteniendo contenedores...",
            status_done="Stack detenido correctamente.",
        )

    @work(thread=True)
    def action_stop_service(self, service: str) -> None:
        svc = service.strip()
        if svc not in DockerManager.VALID_SERVICES:
            valid = ", ".join(DockerManager.VALID_SERVICES)
            self.app.call_from_thread(
                self.query_one(RichLog).write,
                format_status_err(f"Servicio inválido '{escape(svc)}'. Usá: {valid}."),
            )
            return
        self._run_compose(
            f"Deteniendo servicio '{svc}' (aislamiento de fallas)",
            ["stop", svc],
            status_running=f"Deteniendo {svc}...",
            status_done=f"Servicio '{svc}' detenido. Probá /health para ver el 502 gestionado.",
        )

    @work(thread=True)
    def action_start_service(self, service: str) -> None:
        svc = service.strip()
        if svc not in DockerManager.VALID_SERVICES:
            valid = ", ".join(DockerManager.VALID_SERVICES)
            self.app.call_from_thread(
                self.query_one(RichLog).write,
                format_status_err(f"Servicio inválido '{escape(svc)}'. Usá: {valid}."),
            )
            return
        self._run_compose(
            f"Levantando servicio '{svc}'",
            ["start", svc],
            status_running=f"Iniciando {svc}...",
            status_done=f"Servicio '{svc}' iniciado nuevamente.",
        )

    @work(thread=True)
    def action_check_health(self) -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#server_status", Label)
        self._set_log_badge("HEALTH CHECK...", COLOR_INFO)
        self.app.call_from_thread(status.update, " [•] Verificando salud de gateway y backends...")
        self.app.call_from_thread(
            log.write, format_section_header("Live Health & Fault Isolation Check")
        )
        try:
            ok, lines = self.tester.check_health()
            for line in lines:
                self.app.call_from_thread(log.write, format_log_line(line))
            self.app.call_from_thread(
                log.write,
                format_status_ok("Gateway y microservicios saludables.")
                if ok
                else format_status_err("Uno o más servicios no están disponibles."),
            )
            self._set_log_badge(
                "SALUDABLE  •  [Ctrl+L] Limpiar" if ok else "DEGRADADO  •  [Ctrl+L] Limpiar",
                COLOR_SUCCESS if ok else COLOR_ERROR,
            )
        except Exception as err:
            self.app.call_from_thread(
                log.write, format_system_event(f"Error en health check: {escape(str(err))}")
            )
            self._set_log_badge("ERROR  •  [Ctrl+L] Limpiar", COLOR_ERROR)
        self.app.call_from_thread(status.update, " Health check finalizado.")

    @work(thread=True)
    def action_restart_stack(self, service: str | None = None) -> None:
        args = ["restart", service] if service else ["restart"]
        target = service or "todos los servicios"
        self._run_compose(
            f"Reiniciando {target}",
            args,
            status_running=f"Reiniciando {target}...",
            status_done=f"Reinicio de {target} completado.",
        )

    @work(thread=True)
    def action_view_containers(self) -> None:
        self._run_compose(
            "Estado de contenedores Docker",
            ["ps", "--format", "json"],
            status_running="Consultando docker compose ps...",
            status_done="Estado actualizado.",
            mode="ps",
        )

    @work(thread=True)
    def action_view_audit(self) -> None:
        self._run_compose(
            "Nginx Audit Logs (últimas 20 entradas)",
            ["logs", "--tail=20", "reverse-proxy"],
            status_running="Leyendo logs de Nginx...",
            status_done="Logs de auditoría cargados.",
            mode="audit",
        )

    @work(thread=True)
    def action_view_logs(self, service: str | None = None) -> None:
        args = ["logs", "--tail=30"]
        if service:
            args.append(service)
        self._run_compose(
            f"Logs ({service or 'todos los servicios'})",
            args,
            status_running="Obteniendo logs...",
            status_done="Logs cargados.",
            mode="audit" if service == "reverse-proxy" else "compose",
        )

    @work(thread=True)
    def action_run_security(self) -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#server_status", Label)
        self._set_log_badge("SEGURIDAD...", COLOR_INFO)
        self.app.call_from_thread(status.update, " [•] Ejecutando suite de seguridad...")
        self.app.call_from_thread(log.write, format_section_header("Security Verification Suite"))
        try:
            ok = self.tester.test_security()
            msg = (
                format_status_ok("Todas las pruebas de seguridad pasaron.")
                if ok
                else format_status_err("Algunas pruebas de seguridad fallaron.")
            )
            self.app.call_from_thread(log.write, msg)
            self._set_log_badge(
                "SEGURIDAD OK  •  [Ctrl+L] Limpiar" if ok else "FALLÓ  •  [Ctrl+L] Limpiar",
                COLOR_SUCCESS if ok else COLOR_ERROR,
            )
        except Exception as err:
            self.app.call_from_thread(
                log.write, format_system_event(f"Error de seguridad: {escape(str(err))}")
            )
            self._set_log_badge("ERROR  •  [Ctrl+L] Limpiar", COLOR_ERROR)
        self.app.call_from_thread(status.update, " Pruebas de seguridad finalizadas.")

    @work(thread=True)
    def action_inspect_headers(self, country: str = "AR") -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#server_status", Label)
        self._set_log_badge("HEADERS...", COLOR_INFO)
        self.app.call_from_thread(status.update, " [•] Inspeccionando headers del proxy...")
        self.app.call_from_thread(
            log.write, format_section_header("Live Reverse Proxy Header Inspector")
        )
        try:
            ok, lines = self.tester.inspect_proxy_headers(country=country)
            for line in lines:
                self.app.call_from_thread(log.write, format_log_line(line))
            self.app.call_from_thread(
                log.write,
                format_status_ok("Inspección de headers completada.")
                if ok
                else format_status_err("Falló la inspección de headers."),
            )
            self._set_log_badge(
                "HEADERS OK  •  [Ctrl+L] Limpiar" if ok else "ERROR  •  [Ctrl+L] Limpiar",
                COLOR_SUCCESS if ok else COLOR_ERROR,
            )
        except Exception as err:
            self.app.call_from_thread(
                log.write, format_system_event(f"Error en inspección: {escape(str(err))}")
            )
            self._set_log_badge("ERROR  •  [Ctrl+L] Limpiar", COLOR_ERROR)
        self.app.call_from_thread(status.update, " Inspección completada.")

    @work(thread=True)
    def action_simulate_attack(self, mode: str = "all", country: str = "KP") -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#server_status", Label)
        self._set_log_badge(f"SIMULACIÓN ({mode.upper()})...", COLOR_INFO)
        self.app.call_from_thread(status.update, f" [•] Simulando ataque ({mode})...")
        self.app.call_from_thread(
            log.write, format_section_header(f"Interactive Attack Simulator ({mode.upper()})")
        )
        try:
            ok, lines = self.tester.simulate_attack(mode=mode, country=country)
            for line in lines:
                self.app.call_from_thread(log.write, format_log_line(line))
            self.app.call_from_thread(
                log.write,
                format_status_ok("Simulación completada (/audit para ver logs).")
                if ok
                else format_status_err("La simulación terminó con advertencias/errores."),
            )
            self._set_log_badge(
                "SIMULACIÓN OK  •  [Ctrl+L] Limpiar" if ok else "ADVERTENCIA  •  [Ctrl+L] Limpiar",
                COLOR_SUCCESS if ok else COLOR_ERROR,
            )
        except Exception as err:
            self.app.call_from_thread(
                log.write, format_system_event(f"Error en simulación: {escape(str(err))}")
            )
            self._set_log_badge("ERROR  •  [Ctrl+L] Limpiar", COLOR_ERROR)
        self.app.call_from_thread(status.update, " Simulación completada.")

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

        self._safe_ui(
            self._ui_write_log,
            f"\n[bold {COLOR_WARNING}]⏸  Paso {current_idx}/{total} finalizado — "
            f"Presioná [Enter] para continuar a {current_idx + 1}/{total}: {escape(next_name)} "
            f"(o 'q' para cancelar)[/]",
        )
        self._set_log_badge(
            f"PAUSADO ({current_idx}/{total})  •  [Enter] Avanzar",
            COLOR_WARNING,
        )
        self._safe_ui(
            self._ui_set_status,
            f" ⏸ Presioná [Enter] para seguir ({current_idx + 1}/{total}: {next_name})  •  [q] Cancelar",
        )
        self._safe_ui(self._ui_focus_input)
        self._step_event.wait()
        with self._step_lock:
            self._waiting_for_step = False
            return not (self._step_cancelled or self._cancel_event.is_set())

    @work(thread=True)
    def action_run_tests(self) -> None:
        with self._step_lock:
            if self._tests_running:
                already_running = True
            else:
                self._tests_running = True
                self._step_cancelled = False
                self._cancel_event.clear()
                already_running = False

        if already_running:
            self._safe_ui(
                self._ui_write_log,
                format_system_event(
                    "Ya hay una suite de tests en ejecución. Presioná [Enter] para avanzar o 'q' para cancelar."
                ),
            )
            return

        self._set_log_badge("TEST 1/7...", COLOR_INFO)
        self._safe_ui(self._ui_set_status, " [•] Ejecutando suite de 7 tests paso a paso...")
        self._safe_ui(
            self._ui_write_log,
            format_section_header("Suite Completa de Pruebas (7 pasos interactivos)"),
        )
        try:
            ok = self.tester.run_all(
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
                    format_status_ok("Los 7 tests end-to-end pasaron!")
                    if ok
                    else format_status_err("Algunos tests fallaron."),
                )
                self._set_log_badge(
                    "7/7 OK  •  [Ctrl+L] Limpiar" if ok else "FALLARON TESTS  •  [Ctrl+L] Limpiar",
                    COLOR_SUCCESS if ok else COLOR_ERROR,
                )
        except Exception as err:
            self._safe_ui(
                self._ui_write_log,
                format_system_event(f"Error en tests: {escape(str(err))}"),
            )
            self._safe_ui(self._ui_hide_loader)
            self._set_log_badge("ERROR  •  [Ctrl+L] Limpiar", COLOR_ERROR)
        finally:
            with self._step_lock:
                self._tests_running = False
                self._waiting_for_step = False
                self._buffering_step = False
                self._step_buffer = []
        self._safe_ui(self._ui_set_status, " Tests finalizados.  •  [Esc] Volver")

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

        if cmd in ("1", "up"):
            self.action_start_stack()
        elif cmd == "start":
            if len(parts) > 1:
                self.action_start_service(parts[1])
            else:
                self.action_start_stack()
        elif cmd in ("2", "rebuild"):
            self.action_rebuild_stack()
        elif cmd in ("3", "down"):
            self.action_stop_stack()
        elif cmd == "stop":
            if len(parts) > 1:
                self.action_stop_service(parts[1])
            else:
                self.action_stop_stack()
        elif cmd == "health":
            self.action_check_health()
        elif cmd == "restart":
            self.action_restart_stack(parts[1] if len(parts) > 1 else None)
        elif cmd in ("4", "status", "ps", "containers"):
            self.action_view_containers()
        elif cmd in ("5", "audit"):
            self.action_view_audit()
        elif cmd == "logs":
            self.action_view_logs(parts[1] if len(parts) > 1 else None)
        elif cmd in ("6", "test", "tests"):
            self.action_run_tests()
        elif cmd == "security":
            self.action_run_security()
        elif cmd in ("headers", "proxy", "inspect"):
            country = parts[1] if len(parts) > 1 else "AR"
            self.action_inspect_headers(country=country)
        elif cmd in ("simulate", "attack"):
            mode, country = parse_simulate_args(parts[1:])
            self.action_simulate_attack(mode=mode, country=country)
        elif cmd in ("back", "exit", "quit", "q"):
            self.action_go_back()
        else:
            self.query_one(RichLog).write(
                format_system_event(
                    f"Comando desconocido '{escape(raw_text)}'. Escribí /help o seleccioná [1-6]."
                )
            )
