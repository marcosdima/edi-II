"""Shared HTTP client for communicating with the Nginx Reverse Proxy."""

from typing import Any

import requests
import urllib3

from .config import ProxyConfig, get_proxy_config

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class ProxyClient:
    """Thin wrapper around requests for Reverse Proxy HTTPS endpoints."""

    def __init__(self, config: ProxyConfig | None = None) -> None:
        self.config = config or get_proxy_config()

    def _merge_headers(self, extra: dict[str, str] | None = None) -> dict[str, str] | None:
        merged = {**self.config.default_headers, **(extra or {})}
        return merged or None

    def get(
        self,
        endpoint: str,
        timeout: int = 8,
        headers: dict[str, str] | None = None,
    ) -> requests.Response | None:
        """Send a GET request to the reverse proxy."""
        url = f"{self.config.full_https_url}{endpoint}"
        try:
            return requests.get(
                url, headers=self._merge_headers(headers), verify=False, timeout=timeout
            )
        except requests.RequestException:
            return None

    def get_verified(
        self,
        endpoint: str,
        timeout: int = 8,
        headers: dict[str, str] | None = None,
    ) -> requests.Response:
        """Send a GET request with strict TLS verification, propagating transport errors."""
        url = f"{self.config.full_https_url}{endpoint}"
        return requests.get(url, headers=self._merge_headers(headers), verify=True, timeout=timeout)

    def head(
        self,
        endpoint: str,
        timeout: int = 5,
        *,
        use_http: bool = False,
        allow_redirects: bool = False,
        headers: dict[str, str] | None = None,
    ) -> requests.Response | None:
        """Send a HEAD request to the reverse proxy (HTTP or HTTPS)."""
        base = self.config.http_url if use_http else self.config.https_url
        url = f"{base}{self.config.base_path}{endpoint}"
        try:
            return requests.head(
                url,
                headers=self._merge_headers(headers),
                allow_redirects=allow_redirects,
                verify=False,
                timeout=timeout,
            )
        except requests.RequestException:
            return None

    def post(
        self,
        endpoint: str,
        data: dict[str, Any],
        timeout: int = 15,
        headers: dict[str, str] | None = None,
    ) -> requests.Response | None:
        """Send a POST request with JSON payload to the reverse proxy."""
        url = f"{self.config.full_https_url}{endpoint}"
        try:
            return requests.post(
                url,
                json=data,
                headers=self._merge_headers(headers),
                verify=False,
                timeout=timeout,
            )
        except requests.RequestException:
            return None

    def post_raw(
        self,
        endpoint: str,
        body: bytes | str,
        *,
        content_type: str = "application/octet-stream",
        timeout: int = 15,
        headers: dict[str, str] | None = None,
    ) -> requests.Response | None:
        """Send a raw POST request body (used e.g. to test 413 Payload Too Large)."""
        url = f"{self.config.full_https_url}{endpoint}"
        merged = self._merge_headers({"Content-Type": content_type, **(headers or {})})
        try:
            return requests.post(
                url,
                data=body,
                headers=merged,
                verify=False,
                timeout=timeout,
            )
        except requests.RequestException:
            return None

    @staticmethod
    def safe_json(res: requests.Response | None) -> dict[str, Any]:
        """Safely parse a JSON response into a dictionary."""
        if not res:
            return {}
        try:
            data = res.json()
            return data if isinstance(data, dict) else {}
        except (ValueError, requests.exceptions.JSONDecodeError):
            return {}

    @classmethod
    def describe_error(cls, res: requests.Response | None, context: str = "") -> tuple[str, str]:
        """Return a user-friendly (title, detail) pair for managed Nginx/upstream HTTP errors."""
        if res is None:
            detail = "No se pudo conectar al Reverse Proxy."
            if context:
                detail = f"{detail} ({context})"
            return "Error de conexión", detail

        data = cls.safe_json(res)
        proxy_msg = str(data.get("message") or data.get("error") or "").strip()
        code = res.status_code

        titles: dict[int, tuple[str, str]] = {
            403: (
                "Acceso bloqueado (403)",
                "El proxy reverso rechazó la petición por política de seguridad (GeoIP o IP blacklist).",
            ),
            413: (
                "Payload demasiado grande (413)",
                "La solicitud supera el límite permitido por el proxy reverso (5M).",
            ),
            429: (
                "Límite de tráfico excedido (429)",
                "El proxy reverso limitó la solicitud por rate limiting.",
            ),
            502: (
                "Servicio caído / Bad Gateway (502)",
                "El microservicio interno no responde detrás del proxy reverso.",
            ),
            503: (
                "Servicio no disponible (503)",
                "El microservicio interno no está disponible temporalmente.",
            ),
            504: (
                "Timeout del backend (504)",
                "El microservicio interno tardó demasiado en responder.",
            ),
        }
        title, default_detail = titles.get(
            code,
            (
                f"Error HTTP {code}",
                f"El servidor respondió HTTP {code}" + (f" en {context}." if context else "."),
            ),
        )
        detail = proxy_msg or default_detail
        return title, detail
