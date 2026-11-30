"""Dedicated Server view to start/manage Docker, Nginx, and proxy diagnostics."""

from rich.markup import escape
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Input, Label, RichLog, Static

from ..config import ProxyConfig, parse_simulate_args
from ..manager import DockerManager
from ..tester import ProxyTester
from .base_screen import BaseTUIScreen, CommandSpec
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

SERVER_CARDS: list[tuple[str, str, str, str]] = [
    ("1", "START STACK", "docker compose up -d", "action_start_stack"),
    ("2", "REBUILD & UP", "docker compose up -d --build", "action_rebuild_stack"),
    ("3", "STOP STACK", "docker compose down", "action_stop_stack"),
    ("4", "CONTAINERS", "docker compose ps", "action_view_containers"),
    ("5", "AUDIT LOGS", "Live Nginx traffic & TLS logs", "action_view_audit"),
    ("6", "SECURITY SUITE", "GeoIP & Rate Limiting (429)", "action_run_security"),
    ("7", "HEADERS INSPECTOR", "Client -> Nginx -> Upstream", "action_inspect_headers"),
    ("8", "ATTACK SIMULATOR", "GeoIP, IP, DDoS & Payload 413", "action_simulate_attack"),
    ("9", "FULL TEST SUITE", "7 end-to-end proxy checks", "action_run_tests"),
]


class ServerScreen(BaseTUIScreen):
    """Server operations screen managing Docker Compose, Nginx, and security checks."""

    SCREEN_COMMANDS = [
        CommandSpec("/help", "Show available server commands", aliases=("help", "?")),
        CommandSpec("/up", "Start Docker, Nginx & services (or 1)", aliases=("1", "up")),
        CommandSpec("/rebuild", "Rebuild images and start stack (or 2)", aliases=("2", "rebuild")),
        CommandSpec("/down", "Stop and remove containers (or 3)", aliases=("3", "down")),
        CommandSpec(
            "/stop",
            "Stop single service (e.g. chat-service, ai-service) or stack",
            args="[service]",
            aliases=("stop",),
        ),
        CommandSpec(
            "/start",
            "Start single stopped service or full stack",
            args="[service]",
            aliases=("start",),
        ),
        CommandSpec("/restart", "Restart stack or single service", args="[service]"),
        CommandSpec("/health", "Check Gateway, chat & AI health (502/200)", aliases=("health",)),
        CommandSpec("/status", "Inspect Docker containers (or 4)", aliases=("4", "status", "ps")),
        CommandSpec("/audit", "Show recent Nginx audit logs (or 5)", aliases=("5", "audit")),
        CommandSpec("/logs", "Show container logs", args="[service]"),
        CommandSpec(
            "/security", "Run security verification suite (or 6)", aliases=("6", "security")
        ),
        CommandSpec(
            "/headers",
            "Inspect live proxy, TLS & upstream headers (or 7)",
            args="[country]",
            aliases=("7", "headers", "inspect"),
        ),
        CommandSpec(
            "/simulate",
            "Simulate attacks (geo, ip, ddos, payload, all) (or 8)",
            args="[geo|ip|ddos|payload|all] [country]",
            aliases=("8", "simulate", "attack"),
        ),
        CommandSpec("/test", "Run 7 end-to-end proxy tests (or 9)", aliases=("9", "test", "tests")),
        CommandSpec("/clear", "Clear server output log", aliases=("clear", "cls")),
        CommandSpec("/back", "Return to role selection", aliases=("back", "exit", "quit")),
    ]

    BINDINGS = [
        Binding("1", "start_stack", "Start", show=False),
        Binding("2", "rebuild_stack", "Rebuild", show=False),
        Binding("3", "stop_stack", "Stop", show=False),
        Binding("4", "view_containers", "Containers", show=False),
        Binding("5", "view_audit", "Audit", show=False),
        Binding("6", "run_security", "Security", show=False),
        Binding("7", "inspect_headers", "Headers", show=False),
        Binding("8", "simulate_attack", "Simulate", show=False),
        Binding("9", "run_tests", "Tests", show=False),
        Binding("ctrl+l", "clear_log", "Clear", show=False),
        Binding("escape", "go_back", "Back", show=False),
    ]

    def __init__(self, config: ProxyConfig | None = None, auto_start: bool = True) -> None:
        super().__init__(config=config)
        self.auto_start = auto_start
        self.tester = ProxyTester(config=self.config, output=self._emit_tester_line)

    def _emit_tester_line(self, line: str) -> None:
        log = self.query_one(RichLog)
        self.app.call_from_thread(log.write, f"[{COLOR_FOREGROUND}]{escape(line)}[/]")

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
                yield RichLog(
                    classes="tui-log",
                    id="server_log",
                    wrap=True,
                    min_width=20,
                    highlight=False,
                    markup=True,
                    auto_scroll=True,
                )
        yield self.compose_bottom_panel(
            placeholder="Seleccioná [1-9], clickeá una tarjeta o escribí /up, /down, /audit, /security...",
            status_text=" [1-9] Acciones Servidor  •  Escribí / para comandos  •  [Ctrl+L] Limpiar  •  [Esc] Volver",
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

    def action_go_back(self) -> None:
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
        color: str = COLOR_FOREGROUND,
    ) -> int:
        log = self.query_one(RichLog)
        status = self.query_one("#server_status", Label)
        self.app.call_from_thread(status.update, f" [•] {status_running}")
        self.app.call_from_thread(log.write, format_section_header(header))
        proc = DockerManager.run_compose_cmd(args, capture_output=True)
        combined = "\n".join(part for part in (proc.stdout.strip(), proc.stderr.strip()) if part)
        for line in combined.splitlines():
            self.app.call_from_thread(log.write, f"[{color}]{escape(line)}[/]")
        if proc.returncode == 0:
            self.app.call_from_thread(log.write, format_status_ok(status_done))
        else:
            self.app.call_from_thread(
                log.write,
                format_status_err(f"Error ejecutando docker compose (código {proc.returncode})."),
            )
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
                ["ps"],
                status_running="Verificando estado...",
                status_done="Contenedores verificados.",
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
                ["ps"],
                status_running="Verificando estado...",
                status_done="Contenedores verificados.",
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
        self.app.call_from_thread(status.update, " [•] Verificando salud de gateway y backends...")
        self.app.call_from_thread(
            log.write, format_section_header("Live Health & Fault Isolation Check")
        )
        try:
            ok, lines = self.tester.check_health()
            for line in lines:
                self.app.call_from_thread(log.write, f"[{COLOR_FOREGROUND}]{escape(line)}[/]")
            self.app.call_from_thread(
                log.write,
                format_status_ok("Gateway y microservicios saludables.")
                if ok
                else format_status_err("Uno o más servicios no están disponibles."),
            )
        except Exception as err:
            self.app.call_from_thread(
                log.write, format_system_event(f"Error en health check: {escape(str(err))}")
            )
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
            ["ps"],
            status_running="Consultando docker compose ps...",
            status_done="Estado actualizado.",
        )

    @work(thread=True)
    def action_view_audit(self) -> None:
        self._run_compose(
            "Nginx Audit Logs (últimas 20 entradas)",
            ["logs", "--tail=20", "reverse-proxy"],
            status_running="Leyendo logs de Nginx...",
            status_done="Logs de auditoría cargados.",
            color=f"dim {COLOR_MUTED}",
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
            color=f"dim {COLOR_MUTED}",
        )

    @work(thread=True)
    def action_run_security(self) -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#server_status", Label)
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
        except Exception as err:
            self.app.call_from_thread(
                log.write, format_system_event(f"Error de seguridad: {escape(str(err))}")
            )
        self.app.call_from_thread(status.update, " Pruebas de seguridad finalizadas.")

    @work(thread=True)
    def action_inspect_headers(self, country: str = "AR") -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#server_status", Label)
        self.app.call_from_thread(status.update, " [•] Inspeccionando headers del proxy...")
        self.app.call_from_thread(
            log.write, format_section_header("Live Reverse Proxy Header Inspector")
        )
        try:
            ok, lines = self.tester.inspect_proxy_headers(country=country)
            for line in lines:
                self.app.call_from_thread(log.write, f"[{COLOR_FOREGROUND}]{escape(line)}[/]")
            self.app.call_from_thread(
                log.write,
                format_status_ok("Inspección de headers completada.")
                if ok
                else format_status_err("Falló la inspección de headers."),
            )
        except Exception as err:
            self.app.call_from_thread(
                log.write, format_system_event(f"Error en inspección: {escape(str(err))}")
            )
        self.app.call_from_thread(status.update, " Inspección completada.")

    @work(thread=True)
    def action_simulate_attack(self, mode: str = "all", country: str = "KP") -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#server_status", Label)
        self.app.call_from_thread(status.update, f" [•] Simulando ataque ({mode})...")
        self.app.call_from_thread(
            log.write, format_section_header(f"Interactive Attack Simulator ({mode.upper()})")
        )
        try:
            ok, lines = self.tester.simulate_attack(mode=mode, country=country)
            for line in lines:
                self.app.call_from_thread(log.write, f"[{COLOR_FOREGROUND}]{escape(line)}[/]")
            self.app.call_from_thread(
                log.write,
                format_status_ok("Simulación completada (/audit para ver logs).")
                if ok
                else format_status_err("La simulación terminó con advertencias/errores."),
            )
        except Exception as err:
            self.app.call_from_thread(
                log.write, format_system_event(f"Error en simulación: {escape(str(err))}")
            )
        self.app.call_from_thread(status.update, " Simulación completada.")

    @work(thread=True)
    def action_run_tests(self) -> None:
        log = self.query_one(RichLog)
        status = self.query_one("#server_status", Label)
        self.app.call_from_thread(status.update, " [•] Ejecutando 7 tests end-to-end...")
        self.app.call_from_thread(
            log.write, format_section_header("Running 7 End-to-End Proxy Verification Tests")
        )
        try:
            ok = self.tester.run_all()
            self.app.call_from_thread(
                log.write,
                format_status_ok("Los 7 tests end-to-end pasaron!")
                if ok
                else format_status_err("Algunos tests fallaron."),
            )
        except Exception as err:
            self.app.call_from_thread(
                log.write, format_system_event(f"Error en tests: {escape(str(err))}")
            )
        self.app.call_from_thread(status.update, " Tests finalizados.")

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
        elif cmd in ("6", "security"):
            self.action_run_security()
        elif cmd in ("7", "headers", "proxy", "inspect"):
            country = parts[1] if len(parts) > 1 else "AR"
            self.action_inspect_headers(country=country)
        elif cmd in ("8", "simulate", "attack"):
            mode, country = parse_simulate_args(parts[1:])
            self.action_simulate_attack(mode=mode, country=country)
        elif cmd in ("9", "test", "tests"):
            self.action_run_tests()
        elif cmd in ("back", "exit", "quit", "q"):
            self.action_go_back()
        else:
            self.query_one(RichLog).write(
                format_system_event(
                    f"Comando desconocido '{escape(raw_text)}'. Escribí /help o seleccioná [1-9]."
                )
            )
