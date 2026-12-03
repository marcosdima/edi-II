"""Landing role-selection screen with two huge buttons: Server vs Client."""

from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widgets import Button

from ..config import ProxyConfig, get_proxy_config
from .client_screen import ClientConnectScreen
from .server_screen import ServerScreen
from .theme import apply_responsive_classes


class RoleSelectScreen(Screen[None]):
    """Initial launcher screen containing only two huge Server/Client buttons."""

    BINDINGS = [
        Binding("1", "open_server", "Servidor", show=False),
        Binding("s", "open_server", "Servidor", show=False),
        Binding("2", "open_client", "Cliente", show=False),
        Binding("c", "open_client", "Cliente", show=False),
        Binding("left", "focus_server", "Focus Servidor", show=False),
        Binding("right", "focus_client", "Focus Cliente", show=False),
        Binding("escape", "exit_app", "Salir", show=False),
        Binding("q", "exit_app", "Salir", show=False),
    ]

    def __init__(self, config: ProxyConfig | None = None) -> None:
        super().__init__()
        self.config = config or get_proxy_config()

    def compose(self) -> ComposeResult:
        with Horizontal(id="role_split"):
            yield Button(
                "SERVIDOR\n\nLevantar Docker, Nginx\ny microservicios",
                id="btn_server",
                classes="role-big-btn",
            )
            yield Button(
                "CLIENTE\n\nConectarse a un servidor\nya levantado",
                id="btn_client",
                classes="role-big-btn",
            )

    def on_mount(self) -> None:
        apply_responsive_classes(self)
        self.query_one("#btn_server", Button).focus()

    def on_resize(self, event: events.Resize) -> None:
        apply_responsive_classes(self, event.size)

    def action_focus_server(self) -> None:
        self.query_one("#btn_server", Button).focus()

    def action_focus_client(self) -> None:
        self.query_one("#btn_client", Button).focus()

    def action_open_server(self) -> None:
        self.app.push_screen(ServerScreen(config=self.config))

    def action_open_client(self) -> None:
        self.app.push_screen(ClientConnectScreen())

    def action_exit_app(self) -> None:
        self.app.exit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn_server":
            self.action_open_server()
        elif event.button.id == "btn_client":
            self.action_open_client()
