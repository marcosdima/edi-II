import json
import os
import shlex
from dataclasses import dataclass
from urllib.parse import urlsplit

from dotenv import find_dotenv, load_dotenv

# Ensure .env is loaded
load_dotenv(find_dotenv(usecwd=True))

RESERVED_CHAT_USERNAMES: frozenset[str] = frozenset({"ai", "system"})


def is_reserved_chat_username(username: str) -> bool:
    """Return True if username is reserved for non-human system/AI identities."""
    return username.strip().lower() in RESERVED_CHAT_USERNAMES


class Colors:
    """ANSI color escape codes for terminal formatting (minimalist monochrome)."""

    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"

    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    WHITE = "\033[37m"

    @classmethod
    def ok(cls, text: str) -> str:
        return f"{cls.BOLD}✓ {text}{cls.RESET}"

    @classmethod
    def err(cls, text: str) -> str:
        return f"{cls.BOLD}✗ {text}{cls.RESET}"

    @classmethod
    def info(cls, text: str) -> str:
        return f"{cls.DIM}• {text}{cls.RESET}"

    @classmethod
    def warn(cls, text: str) -> str:
        return f"{cls.BOLD}! {text}{cls.RESET}"

    @classmethod
    def header(cls, text: str) -> str:
        return f"\n{cls.BOLD}─── {text} ───{cls.RESET}"


@dataclass
class ProxyConfig:
    """Holds target URLs and port configuration for the Reverse Proxy."""

    http_port: int
    https_port: int
    http_url: str
    https_url: str
    host: str = "localhost"
    base_path: str = ""
    country_code: str = ""

    @property
    def wss_url(self) -> str:
        """WebSocket Secure base URL derived from https_url."""
        if self.https_url.startswith("http://"):
            return self.https_url.replace("http://", "ws://", 1)
        return self.https_url.replace("https://", "wss://", 1)

    @property
    def full_https_url(self) -> str:
        """Full HTTPS base URL including normalized base_path."""
        return f"{self.https_url}{self.base_path}"

    @property
    def default_headers(self) -> dict[str, str]:
        """Optional headers (ngrok skip header and/or X-Country-Code)."""
        headers: dict[str, str] = {}
        skip_env = os.getenv("PROXY_NGROK_SKIP_WARNING", "").strip().lower()
        if "ngrok" in self.host.lower() or skip_env in ("1", "true", "yes"):
            headers["ngrok-skip-browser-warning"] = "true"
        if self.country_code.strip():
            headers["X-Country-Code"] = self.country_code.strip().upper()
        return headers


def normalize_base_path(raw_path: str) -> str:
    """Normalize an optional URL path prefix ('' or '/subpath' without trailing slash)."""
    cleaned = raw_path.strip()
    if not cleaned or cleaned == "/":
        return ""
    if not cleaned.startswith("/"):
        cleaned = f"/{cleaned}"
    return cleaned.rstrip("/")


def build_proxy_config_from_inputs(
    server_url: str,
    base_path: str = "",
    country_code: str = "",
) -> ProxyConfig:
    """Build a ProxyConfig from user-entered server URL/host, optional path, and country code."""
    raw = server_url.strip() or "https://localhost"
    if "://" not in raw:
        raw = f"https://{raw}"

    parsed = urlsplit(raw)
    scheme = parsed.scheme.lower() if parsed.scheme.lower() in ("http", "https") else "https"
    host = parsed.hostname or "localhost"
    explicit_port = parsed.port

    https_port = explicit_port or (80 if scheme == "http" else 443)
    http_port = 80

    if (
        explicit_port is None
        or (scheme == "https" and explicit_port == 443)
        or (scheme == "http" and explicit_port == 80)
    ):
        https_url = f"{scheme}://{host}"
    else:
        https_url = f"{scheme}://{host}:{explicit_port}"

    http_url = f"http://{host}"
    combined_path = normalize_base_path(parsed.path or "")
    extra_path = normalize_base_path(base_path)
    if extra_path:
        combined_path = normalize_base_path(f"{combined_path}{extra_path}")

    return ProxyConfig(
        http_port=http_port,
        https_port=https_port,
        http_url=http_url,
        https_url=https_url,
        host=host,
        base_path=combined_path,
        country_code=country_code.strip().upper(),
    )


def normalize_ngrok_url(raw_domain: str) -> str:
    """Normalize an ngrok domain or URL string into an HTTPS URL."""
    val = raw_domain.strip()
    if not val:
        return ""
    if "://" in val:
        return val.rstrip("/")
    cleaned = val.strip("/")
    if "." in cleaned:
        return f"https://{cleaned}"
    return f"https://{cleaned}.ngrok-free.app"


def get_ngrok_domains() -> list[str]:
    """Return configured ngrok domains from NGROK_DOMAINS (array/CSV) and legacy NGROK_DOMAIN."""
    domains: list[str] = []
    seen: set[str] = set()

    def _add(item: str) -> None:
        cleaned = item.strip().strip("\"'").strip()
        if not cleaned:
            return
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            domains.append(cleaned)

    raw_many = os.getenv("NGROK_DOMAINS", "").strip()
    if raw_many:
        parsed_json: object = None
        if raw_many.startswith("["):
            try:
                parsed_json = json.loads(raw_many)
            except ValueError:
                parsed_json = None
        if isinstance(parsed_json, list):
            for entry in parsed_json:
                if isinstance(entry, str):
                    _add(entry)
        else:
            for part in raw_many.replace(";", ",").split(","):
                _add(part)

    raw_single = os.getenv("NGROK_DOMAIN", "").strip()
    if raw_single:
        _add(raw_single)

    return domains


def get_proxy_config() -> ProxyConfig:
    """Resolves proxy URLs based on environment variables or defaults."""
    raw_host = os.getenv("PROXY_HOST", "localhost").strip()
    host = raw_host.removeprefix("https://").removeprefix("http://").rstrip("/") or "localhost"
    raw_http = os.getenv("PROXY_HTTP_PORT", "80").strip()
    raw_https = os.getenv("PROXY_HTTPS_PORT", "443").strip()

    try:
        http_port = int(raw_http)
    except ValueError:
        http_port = 80

    try:
        https_port = int(raw_https)
    except ValueError:
        https_port = 443

    is_remote_host = host not in ("localhost", "127.0.0.1")
    http_url = (
        f"http://{host}" if (http_port == 80 or is_remote_host) else f"http://{host}:{http_port}"
    )
    https_url = (
        f"https://{host}"
        if (https_port == 443 or is_remote_host)
        else f"https://{host}:{https_port}"
    )

    return ProxyConfig(
        http_port=http_port,
        https_port=https_port,
        http_url=http_url,
        https_url=https_url,
        host=host,
    )


def parse_simulate_args(tokens: list[str]) -> tuple[str, str]:
    """Parse simulate arguments `[geo|ip|ddos|payload|all] [country|--country=XX]`."""
    cleaned_tokens = [p for p in tokens if p != "--country"]
    mode = "all"
    mode_explicit = False
    country = "KP"
    for token in cleaned_tokens:
        if token.startswith("--country="):
            country = token.split("=", 1)[1] or "KP"
        elif token.lower() in ("geo", "ip", "ddos", "payload", "all") and not mode_explicit:
            mode = token.lower()
            mode_explicit = True
        else:
            country = token
    return mode, country


def parse_new_conversation_args(raw: str) -> tuple[str, list[str]] | None:
    """Parse `<title> [user1,user2,...]` supporting quoted titles and spaced commas."""
    text = raw.strip()
    if not text:
        return None
    try:
        tokens = shlex.split(text)
    except ValueError:
        tokens = text.split()
    if not tokens:
        return None
    if len(tokens) == 1:
        return tokens[0].strip("\"'"), []

    # Merge trailing comma-separated participant tokens (e.g. `profe, lucas`)
    idx = len(tokens) - 1
    while idx > 1 and tokens[idx - 1].endswith(","):
        idx -= 1
    users_part = "".join(tokens[idx:])
    title = " ".join(tokens[:idx]).strip("\"'")
    participants = [u.strip().lower() for u in users_part.replace(" ", "").split(",") if u.strip()]
    return title, participants
