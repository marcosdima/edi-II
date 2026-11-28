import asyncio
from unittest.mock import MagicMock, patch

from textual.app import App
from textual.widgets import Input

from cli.tui.ai_screen import AIScreen
from cli.tui.app import ProxyApp
from cli.tui.chat_screen import ChatScreen
from cli.tui.client_screen import ClientConnectScreen, ClientScreen
from cli.tui.inbox_screen import InboxScreen, NewConversationModal, UserChip
from cli.tui.main_screen import MainScreen
from cli.tui.role_screen import RoleSelectScreen
from cli.tui.server_screen import ServerScreen
from cli.tui.theme import format_card, format_chat_message, format_dot_matrix, format_system_event


def test_theme_formatting():
    """Verify formatters generate correct monochrome markup strings."""
    # Current user
    msg_me = format_chat_message(
        sender="marcos",
        content="Testing message",
        created_at="2026-11-12T12:00:00",
        current_user="marcos",
    )
    assert "marcos" in msg_me
    assert "Testing message" in msg_me
    assert "#ffffff" in msg_me

    # Other user
    msg_other = format_chat_message(
        sender="profe",
        content="Other user message",
        created_at="2026-11-12T12:01:00",
        current_user="marcos",
    )
    assert "profe" in msg_other
    assert "#a3a3a3" in msg_other

    # System event
    sys_event = format_system_event("Title updated")
    assert "Title updated" in sys_event
    assert "#737373" in sys_event

    # Card
    card = format_card("CHAT SYSTEM", "[1]", "SQLite relational store")
    assert "CHAT SYSTEM" in card
    assert "[1]" in card

    # Dot Matrix
    dots_single = format_dot_matrix(0, 1)
    assert "●" in dots_single

    dots_multi = format_dot_matrix(1, 3)
    assert "PAGE 2/3" in dots_multi
    assert "●" in dots_multi
    assert "○" in dots_multi


def test_chat_screen_lifecycle_and_messaging():
    """Verify ChatScreen message rendering and submission."""

    async def _test():
        with (
            patch.object(ChatScreen, "api_get") as mock_get,
            patch.object(ChatScreen, "api_post") as mock_post,
        ):
            mock_get.return_value = MagicMock(
                status_code=200,
                json=lambda: {
                    "title": "Exam Prep",
                    "messages": [
                        {
                            "id": 1,
                            "sender": "profe",
                            "content": "Welcome",
                            "created_at": "2026-11-12T10:00:00",
                        }
                    ],
                },
            )

            mock_post.return_value = MagicMock(
                status_code=201,
                json=lambda: {
                    "id": 2,
                    "sender": "marcos",
                    "content": "Hi",
                    "created_at": "2026-11-12T10:01:00",
                },
            )

            screen = ChatScreen(conv_id=5, title="Exam Prep", current_user="marcos")
            app: App[None] = App()

            async with app.run_test() as pilot:
                await app.push_screen(screen)
                assert screen.conv_title == "Exam Prep"
                assert screen.last_seen_id == 1

                inp = screen.query_one(Input)
                inp.value = "Hi"
                await pilot.press("enter")
                assert screen.last_seen_id == 2

    asyncio.run(_test())


def test_proxy_app_main_navigation():
    """Verify ProxyApp loads MainScreen and navigates to screens via input."""

    async def _test():
        with (
            patch("requests.get") as mock_get,
            patch("requests.post") as mock_post,
        ):
            mock_get.return_value = MagicMock(
                status_code=200,
                json=lambda: {"conversations": [], "configuration": {}},
            )
            mock_post.return_value = MagicMock(status_code=200, json=lambda: {})

            app = ProxyApp(initial_view="main")
            async with app.run_test() as pilot:
                assert isinstance(app.screen, MainScreen)

                # Test navigating to Chat
                main_inp = app.screen.query_one(Input)
                main_inp.value = "1"
                await pilot.press("enter")
                await pilot.pause()
                assert isinstance(app.screen, InboxScreen)

                # Back to MainScreen
                await pilot.press("escape")
                await pilot.pause()
                assert isinstance(app.screen, MainScreen)

                # Test navigating to AI
                main_inp = app.screen.query_one(Input)
                main_inp.value = "2"
                await pilot.press("enter")
                await pilot.pause()
                assert isinstance(app.screen, AIScreen)

                # Back to MainScreen
                await pilot.press("escape")
                await pilot.pause()
                assert isinstance(app.screen, MainScreen)

    asyncio.run(_test())


def test_inbox_screen_actions():
    """Verify InboxScreen lists conversations, renders messages, and handles pagination."""

    async def _test():
        with (
            patch.object(InboxScreen, "api_get") as mock_get,
            patch.object(InboxScreen, "api_post") as mock_post,
        ):
            mock_get.return_value = MagicMock(
                status_code=200,
                json=lambda: {
                    "conversations": [
                        {
                            "id": 1,
                            "title": "Project",
                            "created_at": "2026-11-12T00:00:00",
                            "last_messages": [
                                {
                                    "sender": "profe",
                                    "content": "Hello class",
                                    "created_at": "2026-11-12T10:00:00",
                                }
                            ],
                        },
                        {"id": 2, "title": "Lab", "created_at": "2026-11-12T00:00:00"},
                        {"id": 3, "title": "Exam", "created_at": "2026-11-12T00:00:00"},
                        {"id": 4, "title": "Final", "created_at": "2026-11-12T00:00:00"},
                    ]
                },
            )
            mock_post.return_value = MagicMock(status_code=200, json=lambda: {})

            screen = InboxScreen(current_user="marcos")
            app: App[None] = App()
            async with app.run_test() as pilot:
                await app.push_screen(screen)
                grid = screen.query_one("#conversations_grid")
                assert grid is not None
                dots = screen.query_one("#pagination_dots")
                assert dots is not None

                # 4 convs + 1 (Card 0) = 5 items => 2 pages (3 items/page)
                assert screen.total_pages == 2
                assert screen.current_page == 0

                # Navigate next page
                screen.action_next_page()
                assert screen.current_page == 1

                # Navigate prev page
                screen.action_prev_page()
                assert screen.current_page == 0

                # Test typing users
                mock_get.return_value = MagicMock(
                    status_code=200,
                    json=lambda: {"users": [{"username": "marcos", "display_name": "Marcos"}]},
                )
                inp = screen.query_one(Input)
                inp.value = "users"
                await pilot.press("enter")

                # Test typing bare '/' does not crash
                inp.value = "/"
                await pilot.press("enter")

                # Test switching user with /login
                inp.value = "/login profe"
                await pilot.press("enter")
                assert screen.current_user == "profe"

    asyncio.run(_test())


def test_main_screen_cards_and_ai_slash_commands():
    """Verify MainScreen renders 6 MenuCards, slash OptionList selector, and AIScreen /help."""
    from textual.widgets import OptionList

    from cli.tui.main_screen import MenuCard

    async def _test():
        with (
            patch.object(AIScreen, "api_get") as mock_ai_get,
            patch.object(AIScreen, "api_post") as mock_ai_post,
        ):
            mock_ai_get.return_value = MagicMock(
                status_code=200,
                json=lambda: {
                    "configuration": {
                        "provider": "groq",
                        "default_model": "llama-3.3-70b",
                        "api_key_configured": True,
                    }
                },
            )

            app = ProxyApp(initial_view="main")
            async with app.run_test() as pilot:
                assert isinstance(app.screen, MainScreen)
                cards = app.screen.query(MenuCard)
                assert len(cards) == 6

                # Typing '/' shows the OptionList command selector popup
                main_inp = app.screen.query_one(Input)
                palette = app.screen.query_one("#command_palette", OptionList)
                assert palette.display is False
                main_inp.value = "/"
                await pilot.pause()
                assert palette.display is True
                assert palette.option_count == len(MainScreen.SCREEN_COMMANDS)

                main_inp.value = "/au"
                await pilot.pause()
                assert palette.display is True
                await pilot.press("tab")
                await pilot.pause()
                assert main_inp.value == "/audit"
                assert palette.display is False

                main_inp.value = ""
                await pilot.pause()
                assert palette.display is False

                # Navigate to AI Screen
                main_inp.value = "2"
                await pilot.press("enter")
                await pilot.pause()
                assert isinstance(app.screen, AIScreen)

                # Typing /help must NOT trigger api_post
                ai_inp = app.screen.query_one(Input)
                ai_inp.value = "/help"
                await pilot.press("enter")
                await pilot.pause()
                mock_ai_post.assert_not_called()

                # Typing unknown slash command must NOT trigger api_post
                ai_inp.value = "/unknown"
                await pilot.press("enter")
                await pilot.pause()
                mock_ai_post.assert_not_called()

    asyncio.run(_test())


def test_inbox_new_conversation_modal():
    """Verify selecting card 0 opens NewConversationModal with locked Me chip and user chips."""

    async def _test():
        with (
            patch.object(InboxScreen, "api_get") as mock_get,
            patch.object(InboxScreen, "api_post") as mock_post,
            patch.object(NewConversationModal, "api_get") as mock_modal_get,
            patch.object(ChatScreen, "api_get") as mock_chat_get,
        ):
            mock_get.return_value = MagicMock(
                status_code=200,
                json=lambda: {"conversations": [], "title": "Proyecto Final", "messages": []},
            )
            mock_modal_get.return_value = MagicMock(
                status_code=200,
                json=lambda: {
                    "users": [
                        {"username": "marcos", "display_name": "Marcos"},
                        {"username": "profe", "display_name": "Profe"},
                    ]
                },
            )
            mock_post.return_value = MagicMock(
                status_code=201,
                json=lambda: {"conversation_id": 7, "participants": ["marcos", "profe"]},
            )
            mock_chat_get.return_value = MagicMock(
                status_code=200,
                json=lambda: {"title": "Proyecto Final", "messages": []},
            )

            screen = InboxScreen(current_user="marcos")
            app: App[None] = App()
            async with app.run_test() as pilot:
                await app.push_screen(screen)
                await pilot.pause()

                # Trigger card 0 -> opens NewConversationModal
                screen.select_conversation(0)
                await pilot.pause()
                await pilot.pause()
                assert isinstance(app.screen, NewConversationModal)

                # 'Me' chip is selected and cannot be deselected
                me_chip = app.screen.query_one("#chip_me", UserChip)
                assert me_chip.selected is True
                await pilot.click("#chip_me")
                assert me_chip.selected is True

                # Select 'profe' chip
                profe_chip = app.screen.query_one("#chip_profe", UserChip)
                assert profe_chip.selected is False
                await pilot.click("#chip_profe")
                assert profe_chip.selected is True

                app.screen.query_one("#modal_title", Input).value = "Proyecto Final"
                await pilot.click("#btn_create")
                await pilot.pause()

                mock_post.assert_any_call(
                    "/api/chat/conversations",
                    {"title": "Proyecto Final", "participants": ["marcos", "profe"]},
                )

    asyncio.run(_test())


def test_chat_screen_login_non_participant_returns_to_inbox():
    """Verify switching to a user not in the conversation pops ChatScreen back to InboxScreen."""

    async def _test():
        with (
            patch.object(InboxScreen, "api_get") as mock_inbox_get,
            patch.object(InboxScreen, "api_post") as mock_inbox_post,
            patch.object(ChatScreen, "api_get") as mock_chat_get,
            patch.object(ChatScreen, "api_post") as mock_chat_post,
        ):
            mock_inbox_get.return_value = MagicMock(
                status_code=200,
                json=lambda: {"conversations": []},
            )
            mock_inbox_post.return_value = MagicMock(status_code=200, json=lambda: {})
            mock_chat_post.return_value = MagicMock(status_code=200, json=lambda: {})

            def _chat_get_side_effect(endpoint: str, timeout: int = 8):
                if endpoint == "/api/chat/conversations/5/messages":
                    return MagicMock(
                        status_code=200,
                        json=lambda: {"title": "Private Room", "messages": []},
                    )
                if endpoint == "/api/chat/users/intruder/conversations":
                    return MagicMock(
                        status_code=200,
                        json=lambda: {"conversations": [{"id": 99, "title": "Other"}]},
                    )
                return MagicMock(status_code=200, json=lambda: {})

            mock_chat_get.side_effect = _chat_get_side_effect

            app = ProxyApp(initial_view="main")
            async with app.run_test() as pilot:
                inbox = InboxScreen(current_user="marcos")
                chat = ChatScreen(conv_id=5, title="Private Room", current_user="marcos")
                await app.push_screen(inbox)
                await app.push_screen(chat)
                await pilot.pause()
                assert isinstance(app.screen, ChatScreen)

                inp = chat.query_one(Input)
                inp.value = "/login intruder"
                await pilot.press("enter")
                await pilot.pause()
                await pilot.pause()

                assert isinstance(app.screen, InboxScreen)
                assert app.current_user == "intruder"

    asyncio.run(_test())


def test_chat_screen_invite_and_ai_directives():
    """Verify /invite and /ai directives render properly in ChatScreen."""

    async def _test():
        with (
            patch.object(ChatScreen, "api_get") as mock_get,
            patch.object(ChatScreen, "api_post") as mock_post,
        ):
            mock_get.return_value = MagicMock(
                status_code=200,
                json=lambda: {"title": "Lab Room", "messages": []},
            )

            def _post_side_effect(endpoint: str, data: dict, timeout: int = 15):
                content = data.get("content", "")
                if content.startswith("/invite"):
                    return MagicMock(
                        status_code=200,
                        json=lambda: {
                            "type": "system_directive",
                            "directive": "/invite",
                            "message": "User 'profe' invited to 'Lab Room'.",
                        },
                    )
                if content.startswith("/ai"):
                    return MagicMock(
                        status_code=200,
                        json=lambda: {
                            "type": "system_directive",
                            "directive": "/ai",
                            "user_message": {
                                "id": 10,
                                "sender": "marcos",
                                "content": "@ai Explain TLS",
                                "created_at": "2026-11-12T10:00:00",
                            },
                            "ai_message": {
                                "id": 11,
                                "sender": "ai",
                                "content": "TLS encrypts traffic at the gateway.",
                                "created_at": "2026-11-12T10:00:01",
                            },
                        },
                    )
                return MagicMock(status_code=200, json=lambda: {})

            mock_post.side_effect = _post_side_effect

            screen = ChatScreen(conv_id=3, title="Lab Room", current_user="marcos")
            app: App[None] = App()
            async with app.run_test() as pilot:
                await app.push_screen(screen)
                inp = screen.query_one(Input)

                inp.value = "/invite profe"
                await pilot.press("enter")
                await pilot.pause()

                inp.value = "/ai Explain TLS"
                await pilot.press("enter")
                await pilot.pause()
                assert screen.last_seen_id == 11

    asyncio.run(_test())


def test_main_screen_headers_and_simulate_commands():
    """Verify /headers and /simulate commands in MainScreen invoke ProxyTester."""

    async def _test():
        app = ProxyApp(initial_view="main")
        async with app.run_test() as pilot:
            assert isinstance(app.screen, MainScreen)
            with (
                patch.object(
                    app.screen.tester,
                    "inspect_proxy_headers",
                    return_value=(True, ["[1] Client ➔ Nginx Gateway"]),
                ) as mock_hdr,
                patch.object(
                    app.screen.tester,
                    "simulate_attack",
                    return_value=(True, ["[GeoIP] BLOCKED (403)"]),
                ) as mock_sim,
            ):
                inp = app.screen.query_one(Input)
                inp.value = "/headers AR"
                await pilot.press("enter")
                await pilot.pause()
                mock_hdr.assert_called_once_with(country="AR")

                inp.value = "/simulate geo RU"
                await pilot.press("enter")
                await pilot.pause()
                mock_sim.assert_called_once_with(mode="geo", country="RU")

    asyncio.run(_test())


def test_role_select_only_two_buttons_and_server_flow():
    """Verify ProxyApp launches on RoleSelectScreen with 2 buttons and ServerScreen starts stack."""
    import subprocess

    from textual.widgets import Button

    async def _test():
        with patch("cli.tui.server_screen.DockerManager.run_compose_cmd") as mock_compose:
            mock_compose.return_value = subprocess.CompletedProcess(
                ["docker", "compose", "up", "-d"], 0, "Started", ""
            )
            app = ProxyApp()
            async with app.run_test() as pilot:
                assert isinstance(app.screen, RoleSelectScreen)
                buttons = app.screen.query(Button)
                assert len(buttons) == 2
                assert {b.id for b in buttons} == {"btn_server", "btn_client"}
                assert len(app.screen.query(Input)) == 0

                await pilot.click("#btn_server")
                await pilot.pause()
                await pilot.pause()
                assert isinstance(app.screen, ServerScreen)
                mock_compose.assert_any_call(["up", "-d"], capture_output=True)

    asyncio.run(_test())


def test_client_connect_with_path_and_client_screen_flow(monkeypatch):
    """Verify ClientConnectScreen local defaults, country selector, custom path, and ClientScreen."""
    from textual.widgets import Select

    monkeypatch.setenv("PROXY_HOST", "https://remote-should-not-override-local.example.com")
    monkeypatch.delenv("PROXY_HTTPS_PORT", raising=False)

    async def _test():
        with (
            patch("cli.client.requests.get") as mock_get,
            patch("cli.client.requests.post") as mock_post,
        ):
            mock_get.return_value = MagicMock(
                status_code=200,
                json=lambda: {
                    "service": "chat-service",
                    "status": "healthy",
                    "conversations": [],
                    "configuration": {"provider": "groq", "default_model": "llama-3.3-70b"},
                    "proxy_metadata": {
                        "client_ip": "127.0.0.1",
                        "forwarded_proto": "https",
                        "country": "US",
                    },
                },
            )
            mock_post.return_value = MagicMock(
                status_code=201,
                json=lambda: {"status": "created", "user": {"username": "lucas"}},
            )

            app = ProxyApp()
            async with app.run_test() as pilot:
                assert isinstance(app.screen, RoleSelectScreen)
                await pilot.click("#btn_client")
                await pilot.pause()
                assert isinstance(app.screen, ClientConnectScreen)

                # Local defaults prefilled regardless of remote PROXY_HOST
                assert app.screen.query_one("#conn_url", Input).value == "https://localhost"
                assert app.screen.query_one("#conn_path", Input).value == "/"
                assert app.screen.query_one("#conn_user", Input).value == "marcos"
                country_select = app.screen.query_one("#conn_country", Select)
                assert country_select.value == "AR"

                app.screen.query_one("#conn_url", Input).value = "https://proxy.example.com:8443"
                app.screen.query_one("#conn_path", Input).value = "/edi2"
                app.screen.query_one("#conn_user", Input).value = "lucas"
                country_select.value = "US"

                await pilot.click("#btn_connect")
                await pilot.pause()
                await pilot.pause()

                assert isinstance(app.screen, ClientScreen)
                assert app.screen.config.full_https_url == "https://proxy.example.com:8443/edi2"
                assert app.screen.config.country_code == "US"
                assert app.screen.current_user == "lucas"

                called_urls = [c.args[0] for c in mock_get.call_args_list]
                assert "https://proxy.example.com:8443/edi2/api/chat/health" in called_urls
                assert mock_get.call_args_list[0].kwargs["headers"]["X-Country-Code"] == "US"

    asyncio.run(_test())


def test_client_connect_error_shows_expandable_toast():
    """Verify connection errors render a collapsed toast that expands on click to show the body."""
    from textual.widgets import Static

    from cli.tui.toast import ExpandableToast

    async def _test():
        with patch("cli.client.requests.get") as mock_get:
            mock_get.return_value = MagicMock(status_code=403, text='{"error":"Forbidden"}')

            app = ProxyApp()
            async with app.run_test() as pilot:
                await pilot.click("#btn_client")
                await pilot.pause()
                assert isinstance(app.screen, ClientConnectScreen)

                await pilot.click("#btn_connect")
                await pilot.pause()
                await pilot.pause()

                toast = app.screen.query_one(ExpandableToast)
                assert toast.toast_title == "Acceso bloqueado (403)"
                assert toast.expanded is False
                body_widget = toast.query_one(".toast-body", Static)
                assert body_widget.display is False

                await pilot.click(ExpandableToast)
                await pilot.pause()
                assert toast.expanded is True
                assert body_widget.display is True

    asyncio.run(_test())
