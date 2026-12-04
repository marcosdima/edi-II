import subprocess
from unittest.mock import MagicMock, patch

import requests

from cli.config import (
    build_proxy_config_from_inputs,
    get_proxy_config,
    parse_new_conversation_args,
    parse_simulate_args,
)
from cli.manager import DockerManager
from cli.terminal import build_parser
from cli.tester import ProxyTester


def test_proxy_config_default_ports(monkeypatch):
    """Verify default ports resolve to 80 and 443 without trailing port numbers."""
    monkeypatch.delenv("PROXY_HTTP_PORT", raising=False)
    monkeypatch.delenv("PROXY_HTTPS_PORT", raising=False)

    cfg = get_proxy_config()
    assert cfg.http_port == 80
    assert cfg.https_port == 443
    assert cfg.http_url == "http://localhost"
    assert cfg.https_url == "https://localhost"


def test_proxy_config_custom_ports(monkeypatch):
    """Verify custom ports are properly appended to target URLs."""
    monkeypatch.setenv("PROXY_HTTP_PORT", "8080")
    monkeypatch.setenv("PROXY_HTTPS_PORT", "8443")

    cfg = get_proxy_config()
    assert cfg.http_port == 8080
    assert cfg.https_port == 8443
    assert cfg.http_url == "http://localhost:8080"
    assert cfg.https_url == "https://localhost:8443"
    assert cfg.default_headers == {}


def test_proxy_config_custom_host_and_optional_ngrok_header(monkeypatch):
    """Verify PROXY_HOST supports remote/ngrok URLs and enables ngrok header only when needed."""
    monkeypatch.delenv("PROXY_HTTP_PORT", raising=False)
    monkeypatch.delenv("PROXY_HTTPS_PORT", raising=False)
    monkeypatch.delenv("PROXY_NGROK_SKIP_WARNING", raising=False)

    monkeypatch.setenv("PROXY_HOST", "https://my-vps.example.com/")
    cfg_vps = get_proxy_config()
    assert cfg_vps.https_url == "https://my-vps.example.com"
    assert cfg_vps.wss_url == "wss://my-vps.example.com"
    assert cfg_vps.default_headers == {}

    monkeypatch.setenv("PROXY_HOST", "https://abc123.ngrok-free.app/")
    cfg_ngrok = get_proxy_config()
    assert cfg_ngrok.https_url == "https://abc123.ngrok-free.app"
    assert cfg_ngrok.wss_url == "wss://abc123.ngrok-free.app"
    assert cfg_ngrok.default_headers == {"ngrok-skip-browser-warning": "true"}


@patch("cli.manager.subprocess.run")
@patch("cli.manager.shutil.which")
def test_docker_manager_start(mock_which, mock_run):
    """Verify DockerManager.start calls docker compose up -d."""
    mock_which.return_value = "/usr/bin/docker"
    mock_run.return_value = subprocess.CompletedProcess(
        ["docker", "compose", "up", "-d"], 0, "", ""
    )

    code = DockerManager.start(build=False)
    assert code == 0
    mock_run.assert_any_call(
        ["docker", "compose", "up", "-d"],
        text=True,
        capture_output=False,
        check=False,
    )


@patch("cli.client.requests.head")
def test_proxy_tester_redirect_success(mock_head):
    """Verify test_http_redirect succeeds when receiving 301 to https."""
    mock_res = MagicMock()
    mock_res.status_code = 301
    mock_res.headers = {"Location": "https://localhost/api/chat/health"}
    mock_head.return_value = mock_res

    tester = ProxyTester()
    assert tester.test_http_redirect() is True


@patch("cli.client.requests.head")
def test_proxy_tester_redirect_failure(mock_head):
    """Verify test_http_redirect fails when server returns 200 or connection error."""
    mock_res = MagicMock()
    mock_res.status_code = 200
    mock_head.return_value = mock_res

    tester = ProxyTester()
    assert tester.test_http_redirect() is False

    mock_head.side_effect = requests.RequestException("Offline")
    assert tester.test_http_redirect() is False


@patch("cli.client.requests.get")
def test_proxy_tester_gateway_root(mock_get):
    """Verify gateway root test handles 200 OK."""
    mock_res = MagicMock()
    mock_res.status_code = 200
    mock_res.text = '{"status":"active"}'
    mock_get.return_value = mock_res

    tester = ProxyTester()
    assert tester.test_gateway_root() is True


def test_cli_parser():
    """Verify CLI argument parser correctly parses subcommands."""
    parser = build_parser()

    args_status = parser.parse_args(["status"])
    assert args_status.command == "status"

    args_up = parser.parse_args(["up", "--build"])
    assert args_up.command == "up"
    assert args_up.build is True

    args_ai = parser.parse_args(["ai", "What", "is", "Nginx?"])
    assert args_ai.command == "ai"
    assert args_ai.prompt == ["What", "is", "Nginx?"]

    args_sec = parser.parse_args(["security"])
    assert args_sec.command == "security"

    args_aud = parser.parse_args(["audit", "--tail", "15"])
    assert args_aud.command == "audit"
    assert args_aud.tail == 15

    args_hdr = parser.parse_args(["headers", "AR"])
    assert args_hdr.command == "headers"
    assert args_hdr.country == "AR"

    args_sim = parser.parse_args(["simulate", "geo", "--country", "RU"])
    assert args_sim.command == "simulate"
    assert args_sim.mode == "geo"
    assert args_sim.country == "RU"

    args_payload = parser.parse_args(["simulate", "payload"])
    assert args_payload.command == "simulate"
    assert args_payload.mode == "payload"

    args_stop = parser.parse_args(["stop", "ai-service"])
    assert args_stop.command == "stop"
    assert args_stop.service == "ai-service"

    args_start = parser.parse_args(["start", "chat-service"])
    assert args_start.command == "start"
    assert args_start.service == "chat-service"

    args_health = parser.parse_args(["health"])
    assert args_health.command == "health"


@patch("cli.client.requests.get")
def test_proxy_tester_security_headers(mock_get):
    """Verify security headers validation logic."""
    mock_res = MagicMock()
    mock_res.status_code = 200
    mock_res.headers = {
        "Server": "nginx",
        "X-Frame-Options": "SAMEORIGIN",
        "X-Content-Type-Options": "nosniff",
        "X-XSS-Protection": "1; mode=block",
    }
    mock_get.return_value = mock_res

    tester = ProxyTester()
    assert tester.test_security_headers() is True


@patch("cli.client.requests.get")
def test_proxy_tester_access_control(mock_get):
    """Verify perimeter access control tests for GeoIP and IP blocks."""
    tester = ProxyTester()

    # Blocked requests return 403, legitimate return 200
    mock_403 = MagicMock(status_code=403)
    mock_200 = MagicMock(status_code=200)
    mock_get.side_effect = [mock_403, mock_403, mock_200]

    assert tester.test_access_control() is True


@patch("cli.client.requests.get")
def test_proxy_tester_rate_limiting(mock_get):
    """Verify rate limiting detection under burst traffic."""
    tester = ProxyTester()

    # Mock 10 allowed (200) followed by 15 rate-limited (429)
    mock_responses = [MagicMock(status_code=200) for _ in range(10)] + [
        MagicMock(status_code=429) for _ in range(15)
    ]
    mock_get.side_effect = mock_responses

    assert tester.test_rate_limiting() is True


def test_parse_new_conversation_args():
    """Verify quoted titles, unquoted multi-word titles, and spaced participant lists."""
    assert parse_new_conversation_args('"Proyecto Final" profe,lucas') == (
        "Proyecto Final",
        ["profe", "lucas"],
    )
    assert parse_new_conversation_args('"Proyecto Final" profe, lucas') == (
        "Proyecto Final",
        ["profe", "lucas"],
    )
    assert parse_new_conversation_args("Exam Prep profe") == ("Exam Prep", ["profe"])
    assert parse_new_conversation_args("SoloRoom") == ("SoloRoom", [])
    assert parse_new_conversation_args("") is None


def test_nginx_configuration_structure():
    """Verify Nginx configuration files exist and include critical security & proxy directives."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    nginx_conf = (root / "nginx" / "nginx.conf").read_text(encoding="utf-8")
    proxy_conf = (root / "nginx" / "conf.d" / "proxy.conf").read_text(encoding="utf-8")
    headers_inc = (root / "nginx" / "conf.d" / "proxy_headers.inc").read_text(encoding="utf-8")

    assert "server_tokens off;" in nginx_conf
    assert "log_format audit_log" in nginx_conf
    assert "ssl_protocols TLSv1.2 TLSv1.3;" in proxy_conf
    assert "limit_req_zone" in proxy_conf
    assert "include /etc/nginx/conf.d/proxy_headers.inc;" in proxy_conf
    assert "location /api/chat/ws/" in proxy_conf
    assert "location /api/chat/" in proxy_conf
    assert "location /api/ai/" in proxy_conf
    assert "error_page 413 /error_413;" in proxy_conf
    assert "error_page 502 /error_502;" in proxy_conf
    assert "error_page 503 /error_503;" in proxy_conf
    assert "error_page 504 /error_504;" in proxy_conf
    assert "proxy_set_header X-Real-IP $remote_addr;" in headers_inc
    assert "proxy_set_header X-Country-Code $http_x_country_code;" in headers_inc


@patch("cli.client.requests.get")
def test_proxy_tester_inspect_headers_and_simulate(mock_get):
    """Verify ProxyTester live header inspector and interactive attack simulator."""
    tester = ProxyTester()

    mock_chat = MagicMock(
        status_code=200,
        headers={"Server": "nginx", "X-Frame-Options": "SAMEORIGIN"},
        json=lambda: {
            "proxy_metadata": {
                "client_ip": "172.18.0.1",
                "forwarded_proto": "https",
                "country": "AR",
            }
        },
    )
    mock_ai = MagicMock(
        status_code=200,
        headers={"Server": "nginx"},
        json=lambda: {
            "proxy_metadata": {
                "client_ip": "172.18.0.1",
                "forwarded_proto": "https",
                "country": "AR",
            }
        },
    )
    mock_get.side_effect = [mock_chat, mock_ai]
    ok, lines = tester.inspect_proxy_headers(country="AR")
    assert ok is True
    assert any("chat-service:8000" in line for line in lines)
    assert any("ai-service:8000" in line for line in lines)

    # Simulate GeoIP block
    mock_get.side_effect = [MagicMock(status_code=403, text='{"error":"Forbidden"}')]
    ok_geo, geo_lines = tester.simulate_attack(mode="geo", country="KP")
    assert ok_geo is True
    assert any("BLOCKED (403)" in line for line in geo_lines)

    # Simulate IP block
    mock_get.side_effect = [MagicMock(status_code=403, text='{"error":"Forbidden"}')]
    ok_ip, ip_lines = tester.simulate_attack(mode="ip")
    assert ok_ip is True
    assert any("BLOCKED (403)" in line for line in ip_lines)

    # Simulate DDoS burst
    mock_get.side_effect = [MagicMock(status_code=200, text="ok") for _ in range(10)] + [
        MagicMock(status_code=429, text='{"error":"Too Many Requests"}') for _ in range(15)
    ]
    ok_ddos, ddos_lines = tester.simulate_attack(mode="ddos")
    assert ok_ddos is True
    assert any("throttled (429)" in line for line in ddos_lines)

    # Invalid mode
    ok_bad, _ = tester.simulate_attack(mode="invalid_mode")
    assert ok_bad is False


def test_build_proxy_config_from_inputs_and_simulate_parser():
    """Verify client URL/path builder and simulate argument parser."""
    cfg = build_proxy_config_from_inputs(
        "https://abc123.ngrok-free.app:8443/lab",
        base_path="/proxy/",
        country_code="ar",
    )
    assert cfg.host == "abc123.ngrok-free.app"
    assert cfg.https_url == "https://abc123.ngrok-free.app:8443"
    assert cfg.base_path == "/lab/proxy"
    assert cfg.full_https_url == "https://abc123.ngrok-free.app:8443/lab/proxy"
    assert cfg.wss_url == "wss://abc123.ngrok-free.app:8443"
    assert cfg.default_headers == {
        "ngrok-skip-browser-warning": "true",
        "X-Country-Code": "AR",
    }

    assert parse_simulate_args(["all", "geo"]) == ("all", "geo")
    assert parse_simulate_args(["geo", "--country", "RU"]) == ("geo", "RU")
    assert parse_simulate_args(["payload"]) == ("payload", "KP")


@patch("cli.manager.subprocess.run")
@patch("cli.manager.shutil.which")
def test_docker_manager_stop_and_start_service(mock_which, mock_run):
    """Verify selective stop/start of a single service and invalid service rejection."""
    mock_which.return_value = "/usr/bin/docker"
    mock_run.return_value = subprocess.CompletedProcess(
        ["docker", "compose", "stop", "ai-service"], 0, "", ""
    )

    assert DockerManager.stop_service("ai-service") == 0
    assert DockerManager.start_service("ai-service") == 0
    assert DockerManager.stop_service("nonexistent") == 1
    assert DockerManager.start_service("nonexistent") == 1


@patch("cli.client.requests.post")
@patch("cli.client.requests.get")
def test_proxy_tester_health_fault_isolation_and_payload_413(mock_get, mock_post):
    """Verify live health check reports 502 fault isolation and payload simulation checks 413."""
    tester = ProxyTester()

    mock_gw_ok = MagicMock(status_code=200, text='{"status":"active"}')
    mock_chat_ok = MagicMock(status_code=200, text='{"status":"healthy"}')
    mock_ai_502 = MagicMock(
        status_code=502,
        text='{"error":"Bad Gateway","code":502,"message":"Upstream microservice is unreachable"}',
        json=lambda: {
            "error": "Bad Gateway",
            "code": 502,
            "message": "Upstream microservice is unreachable",
        },
    )
    mock_get.side_effect = [mock_gw_ok, mock_chat_ok, mock_ai_502]

    ok_health, health_lines = tester.check_health()
    assert ok_health is False
    assert any("HTTP 502" in line for line in health_lines)
    assert any("Aislamiento de fallas" in line for line in health_lines)

    mock_post.return_value = MagicMock(
        status_code=413,
        text='{"error":"Payload Too Large","code":413,"message":"Request body exceeds Reverse Proxy limit (5M)"}',
    )
    ok_payload, payload_lines = tester.simulate_attack(mode="payload")
    assert ok_payload is True
    assert any("REJECTED (413)" in line for line in payload_lines)


def test_ngrok_tunnel_manager_lifecycle():
    """Verify NgrokTunnelManager parses JSON logs, handles missing binary, and stops cleanly."""
    import io

    from cli.tunnel import NgrokTunnelManager

    mgr = NgrokTunnelManager()

    # Missing binary
    with patch.object(mgr, "find_binary", return_value=None):
        ok, url, msg = mgr.start("https://localhost:443")
        assert ok is False and url == "" and "ngrok" in msg.lower()

    # JSON parser
    pub, err, _ = mgr._parse_log_line(
        '{"lvl":"info","msg":"started tunnel","url":"https://abc999.ngrok-free.app"}'
    )
    assert pub == "https://abc999.ngrok-free.app" and err == ""
    pub_e, err_e, _ = mgr._parse_log_line(
        '{"lvl":"eror","msg":"failed to start tunnel","err":"ERR_NGROK_4018"}'
    )
    assert pub_e == "" and "ERR_NGROK_4018" in err_e
    assert mgr._parse_log_line("ERROR:  ") == ("", "", "")

    # Trailing blank ERROR: line must not overwrite ERR_NGROK_320 JSON error
    fake_err_stdout = io.StringIO(
        '{"lvl":"crit","msg":"command failed","err":"This domain is reserved for another account. ERR_NGROK_320"}\n'
        "ERROR:  failed to start tunnel\n"
        "ERROR:  \n"
    )
    mock_proc_err = MagicMock(stdout=fake_err_stdout)
    mock_proc_err.poll.return_value = 1
    with (
        patch.dict("os.environ", {"NGROK_DOMAINS": "", "NGROK_DOMAIN": ""}),
        patch.object(mgr, "find_binary", return_value="/usr/local/bin/ngrok"),
        patch.object(mgr, "cleanup_orphans", return_value=[]),
        patch("cli.tunnel._extract_ngrok_url_from_api", return_value=""),
        patch("cli.tunnel.subprocess.Popen", return_value=mock_proc_err),
    ):
        ok, url, msg = mgr.start("https://localhost:443", timeout=2.0)
        assert ok is False
        assert url == ""
        assert "ERR_NGROK_320" in msg

    # Successful start + clean stop with mocked Popen (no NGROK_DOMAINS/NGROK_DOMAIN)
    fake_stdout = io.StringIO(
        '{"lvl":"info","msg":"starting web service"}\n'
        '{"lvl":"info","msg":"started tunnel","url":"https://live123.ngrok-free.app"}\n'
    )
    mock_proc = MagicMock(stdout=fake_stdout)
    mock_proc.poll.return_value = None

    with (
        patch.dict("os.environ", {"NGROK_DOMAINS": "", "NGROK_DOMAIN": ""}),
        patch.object(mgr, "find_binary", return_value="/usr/local/bin/ngrok"),
        patch("cli.tunnel.subprocess.Popen", return_value=mock_proc),
        patch("cli.tunnel._extract_ngrok_url_from_api", return_value=""),
    ):
        ok, url, _ = mgr.start("https://localhost:443", timeout=2.0)
        assert ok is True
        assert url == "https://live123.ngrok-free.app"
        assert mgr.is_running is True
        assert mgr.public_url == "https://live123.ngrok-free.app"

        mgr.stop()
        mock_proc.terminate.assert_called_once()
        assert mgr.is_running is False
        assert mgr.public_url == ""

    # NGROK_DOMAINS array tries domains in order and falls back on ERR_NGROK_320
    from cli.config import get_ngrok_domains

    with patch.dict(
        "os.environ",
        {
            "NGROK_DOMAINS": '["first-taken.ngrok-free.dev","second-mine.ngrok-free.dev"]',
            "NGROK_DOMAIN": "",
        },
    ):
        assert get_ngrok_domains() == [
            "first-taken.ngrok-free.dev",
            "second-mine.ngrok-free.dev",
        ]
        proc_first = MagicMock(
            stdout=io.StringIO(
                '{"lvl":"crit","msg":"command failed","err":"This domain is reserved for another account. ERR_NGROK_320"}\n'
            )
        )
        proc_first.poll.return_value = 1
        proc_second = MagicMock(
            stdout=io.StringIO(
                '{"lvl":"info","msg":"started tunnel","url":"https://second-mine.ngrok-free.dev"}\n'
            )
        )
        proc_second.poll.return_value = None
        with (
            patch.object(mgr, "find_binary", return_value="/usr/local/bin/ngrok"),
            patch("cli.tunnel.subprocess.Popen", side_effect=[proc_first, proc_second]) as mock_p,
            patch("cli.tunnel._extract_ngrok_url_from_api", return_value=""),
        ):
            ok, url, _ = mgr.start("https://localhost:443", timeout=2.0)
            assert ok is True
            assert url == "https://second-mine.ngrok-free.dev"
            assert mock_p.call_count == 2
            assert "first-taken.ngrok-free.dev" in mock_p.call_args_list[0].args[0]
            assert "second-mine.ngrok-free.dev" in mock_p.call_args_list[1].args[0]
            mgr.stop()

    # Legacy static domain from NGROK_DOMAIN is also passed via --url
    fake_stdout_domain = io.StringIO(
        '{"lvl":"info","msg":"started tunnel","url":"https://edi2-demo.ngrok-free.app"}\n'
    )
    mock_proc_domain = MagicMock(stdout=fake_stdout_domain)
    mock_proc_domain.poll.return_value = None
    with (
        patch.dict("os.environ", {"NGROK_DOMAINS": "", "NGROK_DOMAIN": "edi2-demo.ngrok-free.app"}),
        patch.object(mgr, "find_binary", return_value="/usr/local/bin/ngrok"),
        patch("cli.tunnel.subprocess.Popen", return_value=mock_proc_domain) as mock_popen,
        patch("cli.tunnel._extract_ngrok_url_from_api", return_value=""),
    ):
        ok, url, _ = mgr.start("https://localhost:443", timeout=2.0)
        assert ok is True
        assert url == "https://edi2-demo.ngrok-free.app"
        popen_cmd = mock_popen.call_args.args[0]
        assert "--url" in popen_cmd and "edi2-demo.ngrok-free.app" in popen_cmd
        mgr.stop()

    # Stale 4040 tunnel that could not be killed must fail clearly instead of hijacking old URL
    with (
        patch.object(mgr, "find_binary", return_value="/snap/bin/ngrok"),
        patch.object(mgr, "cleanup_orphans", return_value=[61512]),
        patch(
            "cli.tunnel._extract_ngrok_url_from_api",
            return_value="https://marrow-tidbit-underline.ngrok-free.dev",
        ),
        patch("cli.tunnel.subprocess.Popen") as mock_popen_stale,
    ):
        ok, url, msg = mgr.start("https://localhost:443", timeout=2.0)
        assert ok is False
        assert url == ""
        assert "61512" in msg
        assert "marrow-tidbit-underline.ngrok-free.dev" in msg
        mock_popen_stale.assert_not_called()
