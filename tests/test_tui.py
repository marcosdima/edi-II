import asyncio
from unittest.mock import MagicMock, patch

import requests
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
from cli.tui.theme import (
    COLOR_ERROR,
    COLOR_INFO,
    COLOR_SUCCESS,
    COLOR_WARNING,
    format_argentina_time,
    format_card,
    format_chat_message,
    format_container_ps_output,
    format_docker_compose_output,
    format_dot_matrix,
    format_log_line,
    format_message_preview,
    format_nginx_audit_lines,
    format_system_event,
    parse_nginx_filter,
)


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
    assert "09:00:00" in msg_me
    assert "#ffffff" in msg_me

    # Message preview converts UTC ISO timestamps (including day wrap) to UTC-3
    preview = format_message_preview(
        sender="marcos",
        content="Buenas noches",
        created_at="2026-11-12T02:15:00+00:00",
        current_user="marcos",
    )
    assert "23:15" in preview
    assert format_argentina_time("2026-11-12T09:00:00-03:00") == "09:00:00"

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

                # Reserved usernames cannot log in or register
                mock_post.reset_mock()
                inp.value = "/login ai"
                await pilot.press("enter")
                assert screen.current_user == "marcos"
                inp.value = "/register ai"
                await pilot.press("enter")
                mock_post.assert_not_called()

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

                main_inp.value = "/ng"
                await pilot.pause()
                assert palette.display is True
                await pilot.press("tab")
                await pilot.pause()
                assert main_inp.value == "/nginx "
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
                inp.value = "/login ai"
                await pilot.press("enter")
                await pilot.pause()
                assert chat.current_user == "marcos"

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
    """Verify ProxyApp launches on RoleSelectScreen with 2 buttons and ServerScreen checks status without auto-starting."""
    import subprocess

    from textual.widgets import Button

    async def _test():
        with patch("cli.tui.server_screen.DockerManager.run_compose_cmd") as mock_compose:
            mock_compose.return_value = subprocess.CompletedProcess(
                ["docker", "compose", "ps", "--format", "json"], 0, "", ""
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
                mock_compose.assert_any_call(["ps", "--format", "json"], capture_output=True)
                assert all(call.args[0] != ["up", "-d"] for call in mock_compose.call_args_list)

    asyncio.run(_test())


def test_client_connect_with_path_and_client_screen_flow(monkeypatch, tmp_path):
    """Verify ClientConnectScreen local defaults, country selector, custom path, and ClientScreen."""
    from textual.widgets import Select

    monkeypatch.setattr("cli.tui.client_screen.LAST_CONNECT_FILE", tmp_path / "last.json")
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
                assert app.screen.query_one("#conn_user", Input).value == "marcos"
                country_select = app.screen.query_one("#conn_country", Select)
                assert country_select.value == "AR"

                app.screen.query_one("#conn_url", Input).value = "https://proxy.example.com:8443"
                app.screen.query_one("#conn_user", Input).value = "lucas"
                country_select.value = "US"

                await pilot.click("#btn_connect")
                await pilot.pause()
                await pilot.pause()

                assert isinstance(app.screen, ClientScreen)
                assert app.screen.config.full_https_url == "https://proxy.example.com:8443"
                assert app.screen.config.country_code == "US"
                assert app.screen.current_user == "lucas"

                called_urls = [c.args[0] for c in mock_get.call_args_list]
                assert "https://proxy.example.com:8443/" in called_urls
                assert mock_get.call_args_list[0].kwargs["headers"]["X-Country-Code"] == "US"
                mock_post.assert_not_called()

    asyncio.run(_test())


def test_client_tls_verification_action_reports_untrusted_certificate():
    from textual.widgets import RichLog

    from cli.config import build_proxy_config_from_inputs

    async def _test():
        with patch(
            "cli.client.requests.get",
            side_effect=requests.exceptions.SSLError(
                "CERTIFICATE_VERIFY_FAILED: self-signed certificate"
            ),
        ) as mock_get:
            screen = ClientScreen(config=build_proxy_config_from_inputs("https://localhost"))
            app = ProxyApp(initial_screen=screen)
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.click("#client_card_5")
                await pilot.pause()
                await pilot.pause()

                mock_get.assert_called_once()
                assert mock_get.call_args.kwargs["verify"] is True
                rendered = "\n".join(strip.text for strip in screen.query_one(RichLog).lines)
                assert "certificado no verificado" in rendered
                assert "Certificado rechazado por la validación TLS" in rendered
                assert "self-signed certificate" in rendered

    asyncio.run(_test())


def test_client_connect_localhost_and_ngrok_mode_selector(monkeypatch, tmp_path):
    """Verify all 5 ClientConnectScreen modes (localhost, ngrok_env, ngrok_words, ngrok_id, custom) and persistence."""
    from textual.widgets import Label, Select

    from cli.tui.client_screen import CONNECTION_MODE_OPTIONS, resolve_server_url
    from cli.tui.toast import ExpandableToast

    last_file = tmp_path / "last_connection.json"
    monkeypatch.setattr("cli.tui.client_screen.LAST_CONNECT_FILE", last_file)
    monkeypatch.setenv(
        "NGROK_DOMAINS",
        '["subtype-percent-sugar.ngrok-free.dev","marrow-tidbit-underline.ngrok-free.dev"]',
    )
    monkeypatch.delenv("NGROK_DOMAIN", raising=False)

    assert [val for _, val in CONNECTION_MODE_OPTIONS] == [
        "localhost",
        "ngrok_env",
        "ngrok_words",
        "ngrok_id",
        "custom",
    ]
    assert resolve_server_url("", "ngrok_env") == "https://subtype-percent-sugar.ngrok-free.dev"
    assert (
        resolve_server_url("abc123", "ngrok_words", "ngrok-free.dev")
        == "https://abc123.ngrok-free.dev"
    )
    assert (
        resolve_server_url("24a1-181-45-120-8", "ngrok_id", "ngrok-free.app")
        == "https://24a1-181-45-120-8.ngrok-free.app"
    )
    assert resolve_server_url("https://localhost", "localhost") == "https://localhost"
    assert resolve_server_url("mi-servidor.com:8443", "custom") == "mi-servidor.com:8443"

    async def _test():
        screen = ClientConnectScreen()
        app = ProxyApp(initial_screen=screen)
        async with app.run_test(size=(90, 28)) as pilot:
            mode_select = screen.query_one("#conn_mode", Select)
            domain_select = screen.query_one("#conn_ngrok_domain", Select)
            url_input = screen.query_one("#conn_url", Input)
            preview = screen.query_one("#conn_preview", Label)

            # 1. Localhost (default)
            assert mode_select.value == "localhost"
            assert url_input.value == "https://localhost"
            assert url_input.display is True
            assert screen.query_one("#conn_domain_col").display is False
            assert screen.query_one("#ngrok_parts_row").display is False

            # 2. Ngrok del .env (NGROK_DOMAINS array selector)
            mode_select.value = "ngrok_env"
            await pilot.pause()
            env_select = screen.query_one("#conn_env_domain", Select)
            assert url_input.display is True
            assert screen.query_one("#conn_env_col").display is True
            assert env_select.value == "https://subtype-percent-sugar.ngrok-free.dev"
            assert url_input.value == "https://subtype-percent-sugar.ngrok-free.dev"
            assert screen.query_one("#conn_domain_col").display is False
            assert screen.query_one("#ngrok_parts_row").display is False
            assert "https://subtype-percent-sugar.ngrok-free.dev/api/..." in str(preview.content)

            env_select.value = "https://marrow-tidbit-underline.ngrok-free.dev"
            await pilot.pause()
            assert url_input.value == "https://marrow-tidbit-underline.ngrok-free.dev"
            assert "https://marrow-tidbit-underline.ngrok-free.dev/api/..." in str(preview.content)

            # 3. Ngrok — 3 palabras
            mode_select.value = "ngrok_words"
            await pilot.pause()
            assert url_input.display is False
            assert screen.query_one("#ngrok_parts_row").display is True
            assert screen.query_one("#conn_domain_col").display is True
            assert domain_select.value == "ngrok-free.dev"
            assert screen.query_one("#ngrok_part_2", Input).display is True
            assert screen.query_one("#ngrok_part_3", Input).display is False

            part0 = screen.query_one("#ngrok_part_0", Input)
            part0.value = "marrow-tidbit-underline"
            await pilot.pause()
            assert part0.value == "marrow"
            assert screen.query_one("#ngrok_part_1", Input).value == "tidbit"
            assert screen.query_one("#ngrok_part_2", Input).value == "underline"
            assert "https://marrow-tidbit-underline.ngrok-free.dev/api/..." in str(preview.content)

            # Incomplete 3-word submit shows validation toast
            screen.query_one("#ngrok_part_2", Input).value = ""
            await pilot.pause()
            await pilot.click("#btn_connect")
            await pilot.pause()
            assert screen.query_one(ExpandableToast).toast_title == "Subdominio incompleto"
            screen.query_one("#ngrok_part_2", Input).value = "underline"
            await pilot.pause()

            # 4. Ngrok — Alfanumérico (5 partes)
            mode_select.value = "ngrok_id"
            await pilot.pause()
            assert url_input.display is False
            assert screen.query_one("#ngrok_parts_row").display is True
            assert screen.query_one("#conn_domain_col").display is True
            assert screen.query_one("#ngrok_part_4", Input).display is True
            assert url_input.value == ""

            part0.value = "24a1-181-45-120-8"
            await pilot.pause()
            assert part0.value == "24a1"
            assert screen.query_one("#ngrok_part_1", Input).value == "181"
            assert screen.query_one("#ngrok_part_4", Input).value == "8"
            assert "https://24a1-181-45-120-8.ngrok-free.dev/api/..." in str(preview.content)

            screen.query_one("#ngrok_part_2", Input).value = "99"
            await pilot.pause()
            assert url_input.value == "24a1-181-99-120-8"
            cfg, _ = screen._build_config_from_form()
            assert cfg.https_url == "https://24a1-181-99-120-8.ngrok-free.dev"
            assert cfg.default_headers["ngrok-skip-browser-warning"] == "true"

            # 5. Texto plano (URL / Host) keeps clean input without mixing previous modes
            mode_select.value = "custom"
            await pilot.pause()
            assert url_input.display is True
            assert screen.query_one("#ngrok_parts_row").display is False
            assert screen.query_one("#conn_domain_col").display is False
            assert url_input.value == ""
            url_input.value = "https://mi-servidor.com:8443/proxy"
            await pilot.pause()
            assert "https://mi-servidor.com:8443/proxy/api/..." in str(preview.content)

            # Switch back to ngrok_id and confirm its 5 parts were preserved independently
            mode_select.value = "ngrok_id"
            await pilot.pause()
            domain_select.value = "ngrok-free.app"
            await pilot.pause()
            assert "https://24a1-181-99-120-8.ngrok-free.app/api/..." in str(preview.content)
            await pilot.press("escape")
            await pilot.pause()

        # Reopening ClientConnectScreen restores the saved ngrok_id 5 parts and domain
        reopened = ClientConnectScreen()
        app2 = ProxyApp(initial_screen=reopened)
        async with app2.run_test(size=(90, 28)):
            assert reopened.query_one("#conn_mode", Select).value == "ngrok_id"
            assert reopened.query_one("#conn_ngrok_domain", Select).value == "ngrok-free.app"
            assert reopened.query_one("#conn_url", Input).value == "24a1-181-99-120-8"
            assert reopened.query_one("#ngrok_part_0", Input).value == "24a1"
            assert reopened.query_one("#ngrok_part_2", Input).value == "99"
            assert reopened.query_one("#ngrok_part_4", Input).value == "8"

    asyncio.run(_test())


def test_client_connect_ngrok_env_missing_shows_toast(monkeypatch, tmp_path):
    """Verify selecting ngrok_env without NGROK_DOMAINS in .env warns clearly instead of failing blindly."""
    from textual.widgets import Label, Select

    from cli.tui.toast import ExpandableToast

    monkeypatch.setattr("cli.tui.client_screen.LAST_CONNECT_FILE", tmp_path / "last_env.json")
    monkeypatch.delenv("NGROK_DOMAINS", raising=False)
    monkeypatch.delenv("NGROK_DOMAIN", raising=False)

    async def _test():
        screen = ClientConnectScreen()
        app = ProxyApp(initial_screen=screen)
        async with app.run_test(size=(90, 28)) as pilot:
            screen.query_one("#conn_mode", Select).value = "ngrok_env"
            await pilot.pause()
            assert screen.query_one("#conn_env_col").display is False
            assert screen.query_one("#conn_url", Input).value == ""
            assert "NGROK_DOMAINS" in str(screen.query_one("#conn_preview", Label).content)

            await pilot.click("#btn_connect")
            await pilot.pause()
            toast = screen.query_one(ExpandableToast)
            assert toast.toast_title == "NGROK_DOMAINS no configurado"

    async def _test_reserved_user():
        screen = ClientConnectScreen()
        app = ProxyApp(initial_screen=screen)
        async with app.run_test(size=(90, 28)) as pilot:
            screen.query_one("#conn_user", Input).value = "ai"
            await pilot.pause()
            await pilot.click("#btn_connect")
            await pilot.pause()
            assert screen.query_one(ExpandableToast).toast_title == "Usuario reservado"

    asyncio.run(_test())
    asyncio.run(_test_reserved_user())


def test_client_connect_error_shows_expandable_toast(monkeypatch, tmp_path):
    """Verify connection errors render a collapsed toast that expands on click to show the body."""
    from textual.widgets import Static

    from cli.tui.toast import ExpandableToast

    monkeypatch.setattr("cli.tui.client_screen.LAST_CONNECT_FILE", tmp_path / "last_err.json")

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


def test_log_formatters_docker_audit_and_security():
    """Verify semantic log formatters for docker ps, compose, nginx audit, and security tests."""
    # Container ps JSON formatting
    ps_json = (
        '{"Service":"reverse-proxy","State":"running","Health":"","Status":"Up 2 minutes",'
        '"Publishers":[{"PublishedPort":80,"TargetPort":80},{"PublishedPort":443,"TargetPort":443}]}\n'
        '{"Service":"chat-service","State":"running","Health":"healthy","Status":"Up 2 minutes (healthy)","Publishers":[]}'
    )
    ps_lines = format_container_ps_output(ps_json)
    assert any("reverse-proxy" in line and ":80→80, :443→443" in line for line in ps_lines)
    assert any(
        "chat-service" in line and "HEALTHY" in line and "interno :8000" in line
        for line in ps_lines
    )

    # Docker compose up output cleanup & semantic colors
    up_lines = format_docker_compose_output(
        "[+] Running 2/2\n ✔ Container chat-service Started\n ✗ Error starting ai-service\n"
    )
    assert any(COLOR_SUCCESS in line and "Started" in line for line in up_lines)
    assert any(COLOR_ERROR in line and "Error" in line for line in up_lines)

    # Nginx connection & attempt log formatting (filtering startup & duplicate rate-limit noise)
    audit_raw = (
        "reverse-proxy  | /docker-entrypoint.sh: Configuration complete; ready for start up\n"
        "reverse-proxy  | 2026/12/03 14:33:02 [notice] 1#1: start worker process 23\n"
        'reverse-proxy  | 2026/12/03 14:33:02 [error] 23#23: *295 limiting requests, excess: 10.435 by zone "ai_limit", client: 172.18.0.1\n'
        'reverse-proxy  | 172.18.0.1 - [29/Nov/2026:23:40:12 +0000] "GET /api/chat/health HTTP/1.1" '
        'status=200 bytes=45 rt=0.002 urt="0.001" ssl="TLSv1.3/TLS_AES_256_GCM_SHA384" country="-" ua="test"\n'
        'reverse-proxy  | 172.18.0.1 - [29/Nov/2026:23:40:13 +0000] "GET /api/ai/health HTTP/1.1" '
        'status=429 bytes=72 rt=0.000 urt="-" ssl="TLSv1.3/TLS_AES_256_GCM_SHA384" country="KP" ua="test"'
    )
    audit_lines = format_nginx_audit_lines(audit_raw)
    assert len(audit_lines) == 2
    assert (
        COLOR_SUCCESS in audit_lines[0]
        and "20:40:12" in audit_lines[0]
        and "[200]" in audit_lines[0]
        and "TLSv1.3" in audit_lines[0]
        and "geo=-" not in audit_lines[0]
    )
    assert (
        COLOR_WARNING in audit_lines[1]
        and "20:40:13" in audit_lines[1]
        and "[429]" in audit_lines[1]
        and "geo=KP" in audit_lines[1]
        and "limitado" in audit_lines[1]
    )
    assert len(format_nginx_audit_lines(audit_raw, limit=1)) == 1

    # Nginx error/warn timestamps also convert from UTC to Argentina (UTC-3)
    err_lines = format_nginx_audit_lines(
        "reverse-proxy  | 2026/12/03 01:33:02 [warn] 23#23: *1 upstream response buffered"
    )
    assert len(err_lines) == 1 and "22:33:02" in err_lines[0] and "[WARN]" in err_lines[0]

    # Default /nginx filter excludes /health noise and keeps real endpoints
    mixed_raw = (
        audit_raw + "\n"
        'reverse-proxy  | 172.18.0.1 - [29/Nov/2026:23:40:14 +0000] "POST /api/chat/conversations HTTP/1.1" '
        'status=201 bytes=120 rt=0.011 urt="0.010" ssl="TLSv1.3/TLS_AES_256_GCM_SHA384" country="AR" ua="test"\n'
        'reverse-proxy  | 172.18.0.1 - [29/Nov/2026:23:40:15 +0000] "GET /api/chat/ws/conversations/1 HTTP/1.1" '
        'status=101 bytes=0 rt=1.000 urt="1.000" ssl="TLSv1.3/TLS_AES_256_GCM_SHA384" country="AR" ua="test"'
    )
    excl_h, q_def, lbl_def = parse_nginx_filter("")
    assert excl_h is True and q_def is None and lbl_def == "sin /health"
    no_health = format_nginx_audit_lines(mixed_raw, exclude_health=excl_h, query=q_def)
    assert any("/api/chat/conversations" in ln for ln in no_health)
    assert any("(WS)" in ln for ln in no_health)
    assert not any("/api/chat/health" in ln for ln in no_health)
    assert any("/api/ai/health" in ln and "[429]" in ln for ln in no_health)
    assert any("1 consulta(s) /health ocultadas" in ln for ln in no_health)

    # Geo-blocked (403) requests to /health are still shown even when exclude_health=True
    geo_health_raw = (
        'reverse-proxy  | 172.18.0.1 - [29/Nov/2026:23:40:16 +0000] "GET /api/chat/health HTTP/1.1" '
        'status=403 bytes=110 rt=0.000 urt="-" ssl="TLSv1.3/TLS_AES_256_GCM_SHA384" country="RU" ua="test"'
    )
    geo_lines = format_nginx_audit_lines(geo_health_raw, exclude_health=True)
    assert len(geo_lines) == 1 and "[403]" in geo_lines[0] and "geo=RU" in geo_lines[0]

    # Explicit status/text/all filters
    excl_429, q_429, _ = parse_nginx_filter("429")
    only_429 = format_nginx_audit_lines(mixed_raw, exclude_health=excl_429, query=q_429)
    assert len(only_429) == 1 and "[429]" in only_429[0]

    excl_all, q_all, _ = parse_nginx_filter("all")
    all_lines = format_nginx_audit_lines(mixed_raw, exclude_health=excl_all, query=q_all)
    assert len(all_lines) == 4

    # Only-200-health logs show clear guidance message when excluded
    only_health_200 = (
        'reverse-proxy  | 172.18.0.1 - [29/Nov/2026:23:40:12 +0000] "GET /api/chat/health HTTP/1.1" '
        'status=200 bytes=45 rt=0.002 urt="0.001" ssl="TLSv1.3/TLS_AES_256_GCM_SHA384" country="-" ua="test"'
    )
    only_health_msg = format_nginx_audit_lines(only_health_200, exclude_health=True)
    assert len(only_health_msg) == 1 and "/nginx all" in only_health_msg[0]

    # Tester log line formatting
    assert COLOR_INFO in format_log_line("─── Test 6: Perimeter Access Control ───")
    assert COLOR_SUCCESS in format_log_line("✓ Geo-blocked request rejected with HTTP 403")
    assert COLOR_ERROR in format_log_line("✗ Expected 403 Forbidden, got 200")
    assert COLOR_WARNING in format_log_line("[GeoIP] GET /api/chat/health ➔ BLOCKED (403)")


def test_proxy_tester_emits_security_output_to_tui_sink():
    """Verify ProxyTester streams security test lines to its custom output callback."""
    from cli.tester import ProxyTester

    captured: list[str] = []
    tester = ProxyTester(output=captured.append)

    with patch("cli.client.requests.get") as mock_get:
        mock_get.return_value = MagicMock(
            status_code=200,
            headers={
                "Server": "nginx",
                "X-Frame-Options": "SAMEORIGIN",
                "X-Content-Type-Options": "nosniff",
                "X-XSS-Protection": "1; mode=block",
            },
        )
        assert tester.test_security_headers() is True

    assert any("Cabeceras de Seguridad" in line for line in captured)
    assert any("X-Frame-Options" in line for line in captured)


def test_server_screen_has_seven_cards_and_step_by_step_run_all():
    """Verify ServerScreen unified test entrypoint (7 cards including ngrok) and 5-step proxy suite."""
    from cli.tester import ProxyTester
    from cli.tui.server_screen import SERVER_CARDS

    assert len(SERVER_CARDS) == 7
    assert SERVER_CARDS[4][1] == "REGISTROS NGINX"
    assert SERVER_CARDS[5][0] == "6"
    assert SERVER_CARDS[5][3] == "action_run_tests"
    assert SERVER_CARDS[6][0] == "7"
    assert SERVER_CARDS[6][3] == "action_toggle_tunnel"

    captured: list[str] = []
    pauses: list[tuple[int, int, str]] = []
    tester = ProxyTester(output=captured.append)

    def _step_wait(idx: int, total: int, next_name: str) -> bool:
        pauses.append((idx, total, next_name))
        # Advance after step 1, cancel after step 2
        return idx < 2

    with (
        patch.object(tester, "test_http_redirect", return_value=True),
        patch.object(tester, "test_gateway_root", return_value=True),
        patch.object(tester, "test_security_headers", return_value=True) as mock_sec,
        patch.object(tester, "test_chat_service", return_value=True) as mock_chat,
        patch.object(tester, "test_ai_service", return_value=True) as mock_ai,
    ):
        ok = tester.run_all(step_wait=_step_wait)

    assert ok is False
    assert len(pauses) == 2
    assert pauses[0][0] == 1 and pauses[0][1] == 5
    assert pauses[1][0] == 2 and pauses[1][1] == 5
    mock_sec.assert_not_called()
    mock_chat.assert_not_called()
    mock_ai.assert_not_called()
    assert any("[1/5]" in line for line in captured)
    assert any("[2/5]" in line for line in captured)
    assert any("Probar manual: curl -i " in line for line in captured)

    # Full 5-step run also excludes chat & AI tests and pauses after step 5 before final summary
    full_pauses: list[tuple[int, int, str]] = []
    with (
        patch.object(tester, "test_http_redirect", return_value=True),
        patch.object(tester, "test_gateway_root", return_value=True),
        patch.object(tester, "test_security_headers", return_value=True),
        patch.object(tester, "test_access_control", return_value=True),
        patch.object(tester, "test_rate_limiting", return_value=True),
        patch.object(tester, "test_chat_service", return_value=True) as mock_chat_full,
        patch.object(tester, "test_ai_service", return_value=True) as mock_ai_full,
    ):
        assert (
            tester.run_all(
                step_wait=lambda idx, total, nxt: full_pauses.append((idx, total, nxt)) or True
            )
            is True
        )
        assert len(full_pauses) == 5
        assert full_pauses[-1] == (5, 5, "el Resumen de Resultados")
        mock_chat_full.assert_not_called()
        mock_ai_full.assert_not_called()


def test_copy_command_bar_copies_on_click():
    """Verify CopyCommandBar appears on set_command and copies the command when clicked."""
    from cli.tui.copy_bar import CopyCommandBar

    async def _test():
        screen = ServerScreen(auto_start=False)
        app = ProxyApp(initial_screen=screen)
        with (
            patch.object(app, "copy_to_clipboard") as mock_osc52,
            patch("cli.tui.copy_bar.copy_text_to_system_clipboard", return_value=True) as mock_sys,
        ):
            async with app.run_test() as pilot:
                bar = screen.query_one("#server_copy_bar", CopyCommandBar)
                assert bar.display is False

                bar.set_command("curl -k -i https://localhost/")
                await pilot.pause()
                assert bar.display is True

                await pilot.click("#server_copy_bar")
                await pilot.pause()
                mock_osc52.assert_called_once_with("curl -k -i https://localhost/")
                mock_sys.assert_called_once_with("curl -k -i https://localhost/")
                assert bar.has_class("copied") is True
                assert bar._copied_timer is not None
                # Focus is restored to Input so Enter immediately advances paused tests
                assert isinstance(app.focused, Input)

                # Setting a new command cancels the previous timer
                bar.set_command("curl -k -I https://localhost/")
                await pilot.pause()
                assert bar._copied_timer is None
                assert bar.has_class("copied") is False

                screen._waiting_for_step = True
                screen._step_event.clear()
                await pilot.press("enter")
                await pilot.pause()
                assert screen._step_event.is_set() is True

                # Typing 'q' while tests are running cancels suite without popping ServerScreen
                screen._tests_running = True
                screen._waiting_for_step = False
                screen._step_cancelled = False
                screen._cancel_event.clear()
                inp = screen.query_one(Input)
                inp.value = "q"
                await pilot.press("enter")
                await pilot.pause()
                assert screen._step_cancelled is True
                assert screen._cancel_event.is_set() is True
                assert app.screen is screen
                screen._tests_running = False

                screen.action_clear_log()
                await pilot.pause()
                assert bar.display is False

    asyncio.run(_test())


def test_step_loader_animation_lifecycle_and_hooks():
    """Verify TestStepLoader tracks pass/fail dots, hides cleanly, and run_all invokes step hooks."""
    from cli.tester import ProxyTester
    from cli.tui.step_loader import TestStepLoader, format_step_dots

    dots = format_step_dots(2, 7)
    assert dots.count("●") == 2
    assert dots.count("○") == 5

    # Failed step 1 must stay red when step 2 starts
    dots_failed = format_step_dots(2, 7, results={1: False})
    assert COLOR_ERROR in dots_failed
    assert COLOR_INFO in dots_failed

    async def _test():
        screen = ServerScreen(auto_start=False)
        app = ProxyApp(initial_screen=screen)
        async with app.run_test() as pilot:
            loader = screen.query_one("#server_step_loader", TestStepLoader)
            assert loader.display is False

            loader.start_step(1, 7, "HTTP -> HTTPS Redirection")
            await pilot.pause()
            assert loader.display is True
            assert loader._timer is not None

            loader.finish_step(False)
            await pilot.pause()
            assert loader._timer is None
            assert loader.has_class("step-err") is True
            assert loader._step_results == {1: False}

            loader.start_step(2, 7, "Gateway Root Endpoint")
            await pilot.pause()
            assert loader._step_results == {1: False}

            screen.action_clear_log()
            await pilot.pause()
            assert loader.display is False
            assert loader._step_results == {}

    asyncio.run(_test())

    started: list[tuple[int, int, str]] = []
    ended: list[tuple[int, int, str, bool, str]] = []
    tester = ProxyTester(output=lambda _line: None)
    with (
        patch.object(tester, "test_http_redirect", return_value=True),
        patch.object(tester, "test_gateway_root", return_value=True),
    ):
        tester.run_all(
            step_wait=lambda idx, _total, _next: idx < 1,
            on_step_start=lambda idx, total, name: started.append((idx, total, name)),
            on_step_end=lambda idx, total, name, passed, cmd: ended.append(
                (idx, total, name, passed, cmd)
            ),
        )
    assert len(started) == 1 and started[0][0] == 1
    assert len(ended) == 1 and ended[0][3] is True and "curl -i" in ended[0][4]


def test_responsive_dashboard_layouts_and_resizing():
    """Verify dashboard cards, centered input, and breakpoints adapt from netbook to wide PC."""
    from cli.tui.main_screen import MenuCard

    async def _test():
        screen = ServerScreen(auto_start=False)
        app = ProxyApp(initial_screen=screen)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            assert screen.has_class("-narrow") is True
            assert screen.has_class("-short") is True
            assert screen.has_class("-dash-stacked") is True

            menu = screen.query_one("#main_menu_list")
            cards = list(screen.query(MenuCard))
            assert len(cards) == 7
            # All 7 cards fit inside stacked top grid without vertical clipping
            assert all(
                c.region.y + c.region.height <= menu.region.y + menu.region.height for c in cards
            )

            # Bottom input wrapper remains horizontally centered
            wrap = screen.query_one(".tui-input-wrapper")
            assert abs((80 - wrap.region.width) // 2 - wrap.region.x) <= 1

            # Resize to 100x28 netbook: side-by-side compact cards all fit without scrolling
            await pilot.resize_terminal(100, 28)
            await pilot.pause()
            assert screen.has_class("-narrow") is True
            assert screen.has_class("-short") is True
            assert screen.has_class("-dash-stacked") is False
            menu = screen.query_one("#main_menu_list")
            assert menu.virtual_size.height <= menu.region.height

            # Resize to 140x40 PC: spacious cards fit cleanly without scrollbar
            await pilot.resize_terminal(140, 40)
            await pilot.pause()
            assert screen.has_class("-narrow") is False
            assert screen.has_class("-short") is False
            menu = screen.query_one("#main_menu_list")
            assert menu.virtual_size.height <= menu.region.height

            # Resize to 180x50 wide PC: workspace stays centered with max-width
            await pilot.resize_terminal(180, 50)
            await pilot.pause()
            assert screen.has_class("-wide") is True
            ws = screen.query_one("#main_workspace")
            assert ws.region.width < 180
            assert abs((180 - ws.region.width) // 2 - ws.region.x) <= 1

    asyncio.run(_test())


def test_responsive_dialogs_and_small_viewports():
    """Verify ClientConnectScreen, NewConversationModal, RoleSelectScreen, and InboxScreen fit 80x24 and 68x22."""
    from textual.widgets import Button

    async def _test():
        # ClientConnectScreen at 80x24 fits inside viewport with centered panel and visible buttons
        conn_screen = ClientConnectScreen()
        app_conn = ProxyApp(initial_screen=conn_screen)
        async with app_conn.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            panel = conn_screen.query_one("#connect_panel")
            btn_connect = conn_screen.query_one("#btn_connect", Button)
            assert panel.region.y >= 0
            assert panel.region.y + panel.region.height <= 24
            assert btn_connect.region.y + btn_connect.region.height <= 24

        # NewConversationModal at 80x24 does not overflow vertically
        with patch.object(
            NewConversationModal,
            "api_get",
            return_value=MagicMock(
                status_code=200,
                json=lambda: {
                    "users": [{"username": u} for u in ("profe", "lucas", "ana", "sofia", "diego")]
                },
            ),
        ):
            modal = NewConversationModal(current_user="marcos")
            app_modal = ProxyApp(initial_screen=modal)
            async with app_modal.run_test(size=(80, 24)) as pilot:
                await pilot.pause()
                dlg = modal.query_one("#new_conv_dialog")
                btn_create = modal.query_one("#btn_create", Button)
                assert dlg.region.y >= 0
                assert dlg.region.y + dlg.region.height <= 24
                assert btn_create.region.y + btn_create.region.height <= 24

        # RoleSelectScreen at 68x22 switches to vertical stack (-xs)
        role_screen = RoleSelectScreen()
        app_role = ProxyApp(initial_screen=role_screen)
        async with app_role.run_test(size=(68, 22)) as pilot:
            await pilot.pause()
            assert role_screen.has_class("-xs") is True
            btn_s = role_screen.query_one("#btn_server", Button)
            btn_c = role_screen.query_one("#btn_client", Button)
            assert btn_c.region.y >= btn_s.region.y + btn_s.region.height

        # InboxScreen at 68x22 stacks cards cleanly and keeps 3-item pagination
        with (
            patch.object(
                InboxScreen,
                "api_get",
                return_value=MagicMock(
                    status_code=200,
                    json=lambda: {
                        "conversations": [
                            {
                                "id": 1,
                                "title": "Proyecto",
                                "last_messages": [
                                    {
                                        "sender": "profe",
                                        "content": "Hola",
                                        "created_at": "2026-12-03T10:00:00",
                                    }
                                ],
                            }
                        ]
                    },
                ),
            ),
            patch.object(
                InboxScreen, "api_post", return_value=MagicMock(status_code=200, json=lambda: {})
            ),
        ):
            inbox = InboxScreen(current_user="marcos")
            app_inbox = ProxyApp(initial_screen=inbox)
            async with app_inbox.run_test(size=(68, 22)) as pilot:
                await pilot.pause()
                assert inbox.has_class("-xs") is True
                cards = list(inbox.query(".conv-card"))
                assert len(cards) == 2
                assert cards[1].region.y >= cards[0].region.y + cards[0].region.height

    asyncio.run(_test())


def test_clipboard_tkinter_fallback_and_ctrl_y_shortcut(monkeypatch):
    """Verify Tk X11 fallback when xclip/xsel/wl-copy are missing and Ctrl+Y copies active command."""
    from cli.tui.copy_bar import CopyCommandBar, copy_text_to_system_clipboard

    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    mock_proc = MagicMock(stdin=MagicMock())
    mock_proc.poll.return_value = None

    with (
        patch("cli.tui.copy_bar.shutil.which", return_value=None),
        patch("cli.tui.copy_bar.importlib.util.find_spec", return_value=object()),
        patch("cli.tui.copy_bar.subprocess.Popen", return_value=mock_proc) as mock_popen,
    ):
        assert copy_text_to_system_clipboard("curl -k -i https://localhost/") is True
        mock_popen.assert_called_once()
        mock_proc.stdin.write.assert_called_once_with(b"curl -k -i https://localhost/")

    async def _test_shortcut():
        screen = ServerScreen(auto_start=False)
        app = ProxyApp(initial_screen=screen)
        with (
            patch.object(app, "copy_to_clipboard") as mock_osc52,
            patch("cli.tui.copy_bar.copy_text_to_system_clipboard", return_value=True) as mock_sys,
        ):
            async with app.run_test() as pilot:
                bar = screen.query_one("#server_copy_bar", CopyCommandBar)
                bar.set_command("curl -k -I https://localhost/")
                await pilot.pause()
                await pilot.press("ctrl+y")
                await pilot.pause()
                mock_osc52.assert_called_once_with("curl -k -I https://localhost/")
                mock_sys.assert_called_once_with("curl -k -I https://localhost/")
                assert bar.has_class("copied") is True

    asyncio.run(_test_shortcut())


def test_server_screen_ngrok_tunnel_toggle_and_guards():
    """Verify ServerScreen card 7 / /tunnel handles missing ngrok, closed port, and active toggle."""
    from textual.widgets import RichLog

    from cli.tui.copy_bar import CopyCommandBar
    from cli.tui.main_screen import MenuCard

    async def _test():
        screen = ServerScreen(auto_start=False)
        app = ProxyApp(initial_screen=screen)
        with (
            patch.object(app, "copy_to_clipboard") as mock_osc52,
            patch(
                "cli.tui.server_screen.copy_text_to_system_clipboard", return_value=True
            ) as mock_sys,
        ):
            async with app.run_test(size=(100, 28)) as pilot:
                card = screen.query_one("#card_tunnel", MenuCard)
                bar = screen.query_one("#server_copy_bar", CopyCommandBar)

                # 1. Missing ngrok binary
                with patch.object(screen.tunnel, "find_binary", return_value=None):
                    screen.action_toggle_tunnel()
                    await pilot.pause()
                    await pilot.pause()
                    assert card.has_class("menu-card-active") is False

                # 2. Local port closed
                with (
                    patch.object(screen.tunnel, "find_binary", return_value="/usr/local/bin/ngrok"),
                    patch.object(screen.tunnel, "is_local_port_open", return_value=False),
                ):
                    screen.action_toggle_tunnel()
                    await pilot.pause()
                    await pilot.pause()
                    assert card.has_class("menu-card-active") is False

                # 3. Successful start + stop toggle via /tunnel
                running = {"state": False}

                def _start(_target_url: str, timeout: float = 12.0):
                    running["state"] = True
                    return True, "https://demo123.ngrok-free.app", "Túnel ngrok activo."

                def _stop():
                    running["state"] = False

                with (
                    patch.object(screen.tunnel, "find_binary", return_value="/usr/local/bin/ngrok"),
                    patch.object(screen.tunnel, "is_local_port_open", return_value=True),
                    patch.object(screen.tunnel, "start", side_effect=_start),
                    patch.object(screen.tunnel, "stop", side_effect=_stop) as mock_stop,
                    patch.object(
                        type(screen.tunnel),
                        "is_running",
                        new_callable=lambda: property(lambda _self: running["state"]),
                    ),
                ):
                    inp = screen.query_one(Input)
                    inp.value = "/tunnel"
                    await pilot.press("enter")
                    await pilot.pause()
                    await pilot.pause()

                    assert card.has_class("menu-card-active") is True
                    assert bar.display is True
                    assert bar.command == "https://demo123.ngrok-free.app"
                    mock_osc52.assert_called_with("https://demo123.ngrok-free.app")
                    mock_sys.assert_called_with("https://demo123.ngrok-free.app")

                    # Toggle off normally
                    with patch.object(screen.tunnel, "cleanup_orphans") as mock_cleanup:
                        await pilot.click("#card_tunnel")
                        await pilot.pause()
                        await pilot.pause()
                        mock_stop.assert_called()
                        mock_cleanup.assert_called()
                        assert screen._tunnel_active is False
                        assert card.has_class("menu-card-active") is False
                        rendered = "\n".join(line.text for line in screen.query_one(RichLog).lines)
                        assert "Túnel ngrok apagado correctamente." in rendered

                    # Also verify clicking #card_tunnel closes when _tunnel_active is True even if proc exited
                    screen._tunnel_active = True
                    running["state"] = False
                    with patch.object(screen.tunnel, "cleanup_orphans") as mock_cleanup:
                        await pilot.click("#card_tunnel")
                        await pilot.pause()
                        await pilot.pause()
                        mock_cleanup.assert_called()
                        assert screen._tunnel_active is False
                        assert card.has_class("menu-card-active") is False
                        rendered = "\n".join(line.text for line in screen.query_one(RichLog).lines)
                        assert "Túnel ngrok apagado correctamente." in rendered

    asyncio.run(_test())


def test_ai_screen_and_chat_ai_render_markdown():
    """Verify AIScreen and ChatScreen render AI responses via Rich Markdown instead of raw text."""
    from textual.widgets import RichLog

    async def _test():
        with (
            patch.object(AIScreen, "api_get") as mock_get,
            patch.object(AIScreen, "api_post") as mock_post,
        ):
            mock_get.return_value = MagicMock(
                status_code=200,
                json=lambda: {
                    "configuration": {
                        "provider": "groq",
                        "default_model": "llama-3.3-70b",
                        "api_key_configured": True,
                    }
                },
            )
            mock_post.return_value = MagicMock(
                status_code=200,
                json=lambda: {
                    "response": {
                        "reply": "## Nginx\n\n- **TLS** termination\n- `X-Real-IP` header",
                        "latency_ms": 12.5,
                        "is_fallback": False,
                    }
                },
            )

            screen = AIScreen()
            app = ProxyApp(initial_screen=screen)
            async with app.run_test(size=(90, 24)) as pilot:
                inp = screen.query_one(Input)
                inp.value = "Que hace Nginx?"
                await pilot.press("enter")
                await pilot.pause()
                await pilot.pause()

                log = screen.query_one(RichLog)
                rendered = "\n".join(strip.text for strip in log.lines)
                assert "Nginx" in rendered
                assert "TLS termination" in rendered
                assert "•" in rendered
                assert "**TLS**" not in rendered
                assert "## Nginx" not in rendered

                # Toggle to raw .md via /raw
                inp.value = "/raw"
                await pilot.press("enter")
                await pilot.pause()
                raw_rendered = "\n".join(strip.text for strip in log.lines)
                assert "## Nginx" in raw_rendered
                assert "**TLS**" in raw_rendered

                # Toggle back via Ctrl+T
                await pilot.press("ctrl+t")
                await pilot.pause()
                back_rendered = "\n".join(strip.text for strip in log.lines)
                assert "## Nginx" not in back_rendered
                assert "TLS termination" in back_rendered

    asyncio.run(_test())


def test_chat_and_ai_math_brackets_empty_fallback_and_raw_md():
    """Verify math in brackets, empty/invisible markdown fallback, and /raw toggle in ChatScreen."""
    from textual.widgets import RichLog

    from cli.tui.theme import render_ai_markdown

    # Reference-only markdown renders blank in Rich; render_ai_markdown must fall back to Text
    fallback_renderable = render_ai_markdown("[1]: https://example.com")
    assert getattr(fallback_renderable, "plain", "") == "[1]: https://example.com"

    async def _test():
        with patch.object(ChatScreen, "api_get") as mock_get:
            mock_get.return_value = MagicMock(
                status_code=200,
                json=lambda: {
                    "title": "Math Room",
                    "messages": [
                        {
                            "id": 1,
                            "sender": "ai",
                            "content": "## Fórmula\n\\[ f(x) = a * x_1 + b \\] y **ok**",
                            "created_at": "2026-11-12T10:00:00",
                        },
                        {
                            "id": 2,
                            "sender": "ai",
                            "content": "   ",
                            "created_at": "2026-11-12T10:01:00",
                        },
                    ],
                },
            )

            screen = ChatScreen(conv_id=9, title="Math Room", current_user="marcos")
            app = ProxyApp(initial_screen=screen)
            async with app.run_test(size=(90, 24)) as pilot:
                await pilot.pause()
                log = screen.query_one(RichLog)
                rendered = "\n".join(strip.text for strip in log.lines)
                assert r"\[ f(x) = a * x_1 + b \]" in rendered
                assert "**ok**" not in rendered
                assert "ok" in rendered
                assert "(sin contenido)" in rendered

                # Toggle raw .md via /raw
                inp = screen.query_one(Input)
                inp.value = "/raw"
                await pilot.press("enter")
                await pilot.pause()
                raw_view = "\n".join(strip.text for strip in log.lines)
                assert "## Fórmula" in raw_view
                assert "**ok**" in raw_view
                assert r"\[ f(x) = a * x_1 + b \]" in raw_view
                assert "(.md crudo)" in raw_view

                # Toggle back via Ctrl+T
                await pilot.press("ctrl+t")
                await pilot.pause()
                restored = "\n".join(strip.text for strip in log.lines)
                assert "## Fórmula" not in restored
                assert "**ok**" not in restored

    asyncio.run(_test())
