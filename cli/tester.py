import re
import socket
import ssl
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from .client import ProxyClient
from .config import Colors, ProxyConfig, get_proxy_config

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class ProxyTester:
    """Performs HTTP and HTTPS verification tests against the Nginx Reverse Proxy."""

    def __init__(
        self,
        config: ProxyConfig | None = None,
        output: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config or get_proxy_config()
        self.client = ProxyClient(self.config)
        self._output = output

    def _emit(self, message: str = "") -> None:
        """Send formatted output either to custom sink (TUI) or stdout (CLI)."""
        if self._output is not None:
            cleaned = _ANSI_RE.sub("", message)
            for line in cleaned.splitlines():
                self._output(line)
        else:
            print(message)

    def test_http_redirect(self) -> bool:
        """Tests that insecure HTTP traffic is redirected with 301 to HTTPS."""
        self._emit(Colors.header("Redirección HTTP -> HTTPS (Puerto 80)"))
        target = f"{self.config.http_url}/api/chat/health"
        self._emit(Colors.info(f"Enviando HEAD a {target} (sin seguir redirecciones)..."))

        res = self.client.head("/api/chat/health", use_http=True, allow_redirects=False, timeout=5)
        if res is None:
            self._emit(Colors.err("Error de conexión."))
            return False

        self._emit(f"Código de estado: {Colors.BOLD}{res.status_code}{Colors.RESET}")
        location = res.headers.get("Location", "Ninguno")
        self._emit(f"Cabecera Location: {location}")

        if res.status_code == 301 and location.startswith("https://"):
            self._emit(Colors.ok("Redirección HTTP a HTTPS activa (301 Moved Permanently)."))
            return True

        self._emit(Colors.err(f"Código de respuesta inesperado: {res.status_code}."))
        return False

    def test_gateway_root(self) -> bool:
        """Tests gateway root overview endpoint."""
        self._emit(Colors.header("Endpoint Raíz del Gateway (Puerto 443)"))
        target = f"{self.config.https_url}/"
        self._emit(Colors.info(f"Enviando GET a {target}..."))

        start = time.perf_counter()
        res = self.client.get("/", timeout=5)
        latency = round((time.perf_counter() - start) * 1000, 2)

        if res is None:
            self._emit(Colors.err("No se pudo conectar con el Gateway."))
            return False

        self._emit(f"Estado: {Colors.BOLD}{res.status_code}{Colors.RESET} ({latency} ms)")
        self._emit(f"Respuesta: {res.text.strip()}")

        if res.status_code == 200:
            self._emit(Colors.ok("Gateway accesible correctamente por HTTPS."))
            return True
        return False

    def test_chat_service(self) -> bool:
        """Executes full Chat microservice workflow through the Reverse Proxy."""
        self._emit(Colors.header("Flujo del Microservicio de Chat (/api/chat/)"))

        # 1. User Registration
        self._emit(
            Colors.info(
                f"1. Registrando usuarios de prueba en {self.config.https_url}/api/chat/auth/register..."
            )
        )
        r1 = self.client.post(
            "/api/chat/auth/register",
            {"username": "marcos", "display_name": "Marcos Di Matteo"},
            timeout=5,
        )
        r2 = self.client.post(
            "/api/chat/auth/register",
            {"username": "profe", "display_name": "Profesor Linux"},
            timeout=5,
        )
        u_res = self.client.get("/api/chat/users", timeout=5)
        if r1 is None or r2 is None or u_res is None:
            self._emit(Colors.err("Error registrando usuarios: sin respuesta del proxy."))
            return False

        if u_res.status_code == 200:
            total_u = self.client.safe_json(u_res).get("total_users", 0)
            self._emit(Colors.ok(f"Usuarios registrados y verificados ({total_u} activos)."))
        else:
            self._emit(Colors.warn("El listado de usuarios devolvió un código distinto de 200."))

        # 2. Health Check
        self._emit(
            Colors.info(f"2. Verificando salud del chat: {self.config.https_url}/api/chat/health")
        )
        h_res = self.client.get("/api/chat/health", timeout=5)
        if h_res is None:
            self._emit(Colors.err("No se pudo alcanzar chat-service."))
            return False
        if h_res.status_code != 200:
            self._emit(Colors.err(f"Falló el health check de chat: HTTP {h_res.status_code}"))
            return False
        self._emit(Colors.ok("chat-service responde saludable (200 OK)."))

        # 3. Create Conversation
        payload = {"title": "Prueba Integración CLI", "participants": ["marcos", "profe"]}
        self._emit(
            Colors.info(f"3. Creando sala: POST {self.config.https_url}/api/chat/conversations")
        )
        c_res = self.client.post("/api/chat/conversations", payload, timeout=5)
        if c_res is None:
            self._emit(Colors.err("Error creando sala: sin respuesta del proxy."))
            return False
        if c_res.status_code != 201:
            self._emit(Colors.err(f"No se pudo crear la sala: {c_res.text}"))
            return False
        c_data = self.client.safe_json(c_res)
        conv_id = c_data["conversation_id"]
        self._emit(
            Colors.ok(
                f"Sala #{conv_id} creada. Protocolo reenviado: {c_data.get('proxy_metadata', {}).get('forwarded_proto')}"
            )
        )

        # 4. Post Message
        msg_endpoint = f"/api/chat/conversations/{conv_id}/messages"
        msg_payload = {"sender": "marcos", "content": "Mensaje enviado desde la suite de pruebas"}
        self._emit(Colors.info(f"4. Enviando mensaje: POST {self.config.https_url}{msg_endpoint}"))
        m_res = self.client.post(msg_endpoint, msg_payload, timeout=5)
        if m_res is None or m_res.status_code != 201:
            detail = m_res.text if m_res is not None else "sin respuesta"
            self._emit(Colors.err(f"Error enviando mensaje: {detail}"))
            return False
        self._emit(Colors.ok("Mensaje persistido en SQLite a través del proxy."))

        # 5. Execute Directive
        self._emit(Colors.info("5. Probando directiva /members (no debe guardarse como mensaje)"))
        d_res = self.client.post(
            msg_endpoint, {"sender": "marcos", "content": "/members"}, timeout=5
        )
        d_data = self.client.safe_json(d_res)
        if (
            d_res is not None
            and d_res.status_code == 200
            and d_data.get("type") == "system_directive"
        ):
            members = [m["username"] for m in d_data.get("members", [])]
            self._emit(Colors.ok(f"Directiva ejecutada. Participantes: {members}"))
        else:
            self._emit(Colors.err("Falló la ejecución de la directiva."))
            return False

        # 6. Fetch Messages
        self._emit(
            Colors.info(f"6. Consultando historial: GET {self.config.https_url}{msg_endpoint}")
        )
        list_res = self.client.get(msg_endpoint, timeout=5)
        if list_res is None or list_res.status_code != 200:
            self._emit(Colors.err("Error al obtener mensajes."))
            return False
        msgs = self.client.safe_json(list_res).get("messages", [])
        self._emit(
            Colors.ok(f"Se recuperaron {len(msgs)} mensajes persistentes (directivas excluidas).")
        )

        self._emit(Colors.ok("Flujo completo de chat-service verificado vía Proxy Reverso."))
        return True

    def test_ai_service(self, prompt: str = "Explicá qué es un proxy reverso en 1 frase") -> bool:
        """Executes AI generation through the Reverse Proxy."""
        self._emit(Colors.header("Microservicio de IA (/api/ai/)"))

        # 1. Health & Info
        self._emit(
            Colors.info(f"Consultando configuración de IA: GET {self.config.https_url}/api/ai/info")
        )
        i_res = self.client.get("/api/ai/info", timeout=5)
        if i_res is None:
            self._emit(Colors.err("No se pudo alcanzar ai-service."))
            return False
        if i_res.status_code == 200:
            cfg = self.client.safe_json(i_res).get("configuration", {})
            self._emit(
                f"Proveedor: {Colors.BOLD}{cfg.get('provider')}{Colors.RESET} | "
                f"Modelo: {Colors.BOLD}{cfg.get('default_model')}{Colors.RESET} | "
                f"API Key: {cfg.get('api_key_configured')}"
            )
        else:
            self._emit(Colors.warn("No se pudo obtener la configuración de ai-service."))

        # 2. Generation Request
        self._emit(Colors.info(f"Enviando consulta a la IA vía proxy: '{prompt}'"))
        start = time.perf_counter()
        res = self.client.post("/api/ai/generate", {"prompt": prompt}, timeout=30)
        elapsed = round((time.perf_counter() - start) * 1000, 2)

        if res is None:
            self._emit(Colors.err("Error consultando a la IA: sin respuesta del proxy."))
            return False
        if res.status_code != 200:
            self._emit(Colors.err(f"Error en generación IA: HTTP {res.status_code} - {res.text}"))
            return False

        data = self.client.safe_json(res)
        resp = data.get("response", {})
        reply = resp.get("reply", "").strip()
        is_fallback = resp.get("is_fallback", False)
        model = resp.get("model", "desconocido")
        latency = resp.get("latency_ms", elapsed)

        self._emit(f"\n{Colors.BOLD}Modelo:{Colors.RESET} {model}")
        self._emit(f"{Colors.BOLD}Latencia:{Colors.RESET} {latency} ms (Total: {elapsed} ms)")
        self._emit(
            f"{Colors.BOLD}Modo:{Colors.RESET} {'Fallback / Offline' if is_fallback else 'Proveedor online'}"
        )
        self._emit(f"\n{Colors.BOLD}Respuesta IA:{Colors.RESET}\n{reply}\n")

        self._emit(Colors.ok("Consulta de IA enrutada correctamente a través del Proxy Reverso."))
        return True

    def test_security_headers(self) -> bool:
        """Verifies OWASP security headers and server version masking on HTTPS."""
        self._emit(Colors.header("Cabeceras de Seguridad y Ocultamiento de Versión"))
        res = self.client.get("/", timeout=5)
        if res is None:
            self._emit(Colors.err("Error verificando cabeceras: sin respuesta del proxy."))
            return False

        headers = res.headers
        server_header = headers.get("Server", "")
        if "/" in server_header:
            self._emit(Colors.err(f"La cabecera Server expone la versión: '{server_header}'"))
            return False
        self._emit(Colors.ok(f"Cabecera Server ocultada correctamente: '{server_header}'"))

        expected_headers = [
            ("X-Frame-Options", "SAMEORIGIN"),
            ("X-Content-Type-Options", "nosniff"),
            ("X-XSS-Protection", "1; mode=block"),
        ]
        for h_name, expected_val in expected_headers:
            actual = headers.get(h_name)
            if not actual or expected_val not in actual:
                self._emit(Colors.err(f"Cabecera de seguridad faltante o inválida: {h_name}"))
                return False
            self._emit(Colors.ok(f"Cabecera verificada: {h_name}: {actual}"))

        return True

    def test_access_control(self) -> bool:
        """Verifies Perimeter Geo-blocking and IP Blacklisting return 403 Forbidden."""
        self._emit(Colors.header("Control de Acceso Perimetral (GeoIP y Lista Negra de IP)"))

        # 1. Geo-blocking with simulated sanctioned country
        self._emit(Colors.info("1. Probando bloqueo geográfico con X-Country-Code: BLOCKED"))
        res_geo = self.client.get(
            "/api/chat/health", headers={"X-Country-Code": "BLOCKED"}, timeout=5
        )
        if res_geo is None:
            self._emit(Colors.err("Error en prueba GeoIP: sin respuesta del proxy."))
            return False
        if res_geo.status_code != 403:
            self._emit(Colors.err(f"Se esperaba 403 Forbidden, se recibió {res_geo.status_code}"))
            return False
        self._emit(Colors.ok("Solicitud bloqueada por país rechazada con HTTP 403 por Nginx."))

        # 2. IP Blocking simulation
        self._emit(Colors.info("2. Probando bloqueo de IP con X-Simulate-Blocked-IP: 1"))
        res_ip = self.client.get(
            "/api/ai/health", headers={"X-Simulate-Blocked-IP": "1"}, timeout=5
        )
        if res_ip is None:
            self._emit(Colors.err("Error en prueba de IP bloqueada: sin respuesta del proxy."))
            return False
        if res_ip.status_code != 403:
            self._emit(Colors.err(f"Se esperaba 403 Forbidden, se recibió {res_ip.status_code}"))
            return False
        self._emit(Colors.ok("Solicitud desde IP restringida rechazada con HTTP 403 por Nginx."))

        # 3. Legitimate request with allowed country code
        self._emit(Colors.info("3. Probando solicitud legítima con X-Country-Code: AR"))
        res_ok = self.client.get("/api/chat/health", headers={"X-Country-Code": "AR"}, timeout=5)
        if res_ok is None:
            self._emit(Colors.err("Error en solicitud legítima: sin respuesta del proxy."))
            return False
        if res_ok.status_code != 200:
            self._emit(Colors.err(f"La solicitud legítima falló con HTTP {res_ok.status_code}"))
            return False
        self._emit(Colors.ok("Solicitud legítima permitida a través del proxy (HTTP 200)."))
        return True

    def test_rate_limiting(self) -> bool:
        """Verifies Nginx Rate Limiting returns HTTP 429 Too Many Requests under burst."""
        self._emit(Colors.header("Rate Limiting en Nginx (limit_req y HTTP 429)"))
        target = f"{self.config.https_url}/api/ai/health"
        self._emit(Colors.info(f"Disparando ráfaga concurrente de 25 solicitudes a {target}..."))

        with ThreadPoolExecutor(max_workers=10) as pool:
            responses = list(
                pool.map(lambda _: self.client.get("/api/ai/health", timeout=3), range(25))
            )

        status_codes = [r.status_code for r in responses if r is not None]
        if not status_codes:
            self._emit(Colors.err("Error en prueba de rate limiting: sin respuesta del proxy."))
            return False

        count_200 = status_codes.count(200)
        count_429 = status_codes.count(429)
        self._emit(
            f"Resultados: {Colors.GREEN}{count_200} permitidas (200){Colors.RESET}, "
            f"{Colors.YELLOW}{count_429} limitadas (429){Colors.RESET}"
        )

        if count_429 == 0:
            self._emit(Colors.err("El rate limiting no disparó ninguna respuesta 429."))
            return False

        self._emit(Colors.ok("Rate limiting activado correctamente con respuestas HTTP 429."))
        return True

    def _probe_tls(self) -> str:
        """Inspect negotiated TLS protocol and cipher suite against the proxy."""
        if not self.config.https_url.startswith("https://"):
            return "N/A (HTTP)"
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        try:
            with (
                socket.create_connection(
                    (self.config.host, self.config.https_port), timeout=1.5
                ) as sock,
                ctx.wrap_socket(sock, server_hostname=self.config.host) as tls_sock,
            ):
                proto = tls_sock.version() or "unknown"
                cipher = tls_sock.cipher()
                cipher_name = cipher[0] if cipher else "unknown"
                return f"{proto} ({cipher_name})"
        except OSError:
            return "unavailable"

    def check_health(self) -> tuple[bool, list[str]]:
        """Check Gateway, chat-service, and ai-service health in parallel through Nginx."""
        if self._output is None:
            self._emit(Colors.header("Live Health & Fault Isolation Check"))
        targets = [
            ("Gateway (Nginx)", "/"),
            ("chat-service", "/api/chat/health"),
            ("ai-service", "/api/ai/health"),
        ]

        def _probe(item: tuple[str, str]) -> tuple[str, str, int | None, float, str]:
            name, path = item
            start = time.perf_counter()
            res = self.client.get(path, timeout=4)
            ms = round((time.perf_counter() - start) * 1000, 1)
            if res is None:
                return name, path, None, ms, "Sin respuesta del Reverse Proxy"
            if res.status_code == 200:
                return name, path, 200, ms, "OK"
            title, detail = self.client.describe_error(res, context=path)
            return name, path, res.status_code, ms, f"{title}: {detail}"

        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(_probe, targets))

        lines: list[str] = []
        gateway_up = False
        backend_down = False
        all_healthy = True

        for name, path, code, ms, detail in results:
            if code == 200:
                if path == "/":
                    gateway_up = True
                lines.append(f"[OK]   {name:<16} {path:<18} ➔ 200 OK ({ms} ms)")
            elif code is None:
                all_healthy = False
                lines.append(f"[DOWN] {name:<16} {path:<18} ➔ OFFLINE ({detail})")
            else:
                all_healthy = False
                if path != "/":
                    backend_down = True
                lines.append(f"[ERR]  {name:<16} {path:<18} ➔ HTTP {code} ({ms} ms) — {detail}")

        if gateway_up and backend_down:
            lines.append("")
            lines.append(
                "Aislamiento de fallas activo: Nginx sigue operativo y devolvió un error gestionado para el backend caído."
            )

        if self._output is None:
            for line in lines:
                self._emit(line)
        return all_healthy, lines

    def inspect_proxy_headers(self, country: str = "AR") -> tuple[bool, list[str]]:
        """Inspects and compares Client -> Nginx -> Upstream headers across both services."""
        if self._output is None:
            self._emit(Colors.header("Live Reverse Proxy Header Inspector"))
        req_headers = {"X-Country-Code": country.upper()}
        chat_res = self.client.get("/api/chat/users", headers=req_headers, timeout=5)
        ai_res = self.client.get("/api/ai/info", headers=req_headers, timeout=5)

        if chat_res is None or ai_res is None:
            msg = "Unable to reach Reverse Proxy or upstream services."
            if self._output is None:
                self._emit(Colors.err(msg))
            return False, [msg]

        if chat_res.status_code != 200 or ai_res.status_code != 200:
            msg = f"Unexpected status codes (chat={chat_res.status_code}, ai={ai_res.status_code})."
            if self._output is None:
                self._emit(Colors.err(msg))
            return False, [msg]

        gw_headers = chat_res.headers
        chat_meta = self.client.safe_json(chat_res).get("proxy_metadata", {})
        ai_meta = self.client.safe_json(ai_res).get("proxy_metadata", {})
        tls_info = self._probe_tls()

        lines = [
            f"[1] Client ➔ Nginx Gateway ({self.config.full_https_url})",
            f"    TLS Handshake       : {tls_info}",
            f"    Sent Header         : X-Country-Code: {country.upper()}",
            f"    Server Masking      : Server: {gw_headers.get('Server', 'unknown')}",
            f"    X-Frame-Options     : {gw_headers.get('X-Frame-Options', 'missing')}",
            f"    X-Content-Type-Opt  : {gw_headers.get('X-Content-Type-Options', 'missing')}",
            f"    X-XSS-Protection    : {gw_headers.get('X-XSS-Protection', 'missing')}",
            f"    Referrer-Policy     : {gw_headers.get('Referrer-Policy', 'missing')}",
            "",
            "[2] Nginx ➔ chat-service:8000 (/api/chat/users)",
            f"    X-Real-IP           : {chat_meta.get('client_ip', 'unknown')}",
            f"    X-Forwarded-Proto   : {chat_meta.get('forwarded_proto', 'unknown')}",
            f"    X-Country-Code      : {chat_meta.get('country', 'unknown')}",
            "",
            "[3] Nginx ➔ ai-service:8000 (/api/ai/info)",
            f"    X-Real-IP           : {ai_meta.get('client_ip', 'unknown')}",
            f"    X-Forwarded-Proto   : {ai_meta.get('forwarded_proto', 'unknown')}",
            f"    X-Country-Code      : {ai_meta.get('country', 'unknown')}",
        ]
        if self._output is None:
            for line in lines:
                self._emit(line)
            self._emit(Colors.ok("Proxy header inspection completed."))
        return True, lines

    def simulate_attack(self, mode: str = "all", country: str = "KP") -> tuple[bool, list[str]]:
        """Simulates GeoIP blocking, IP blacklisting, DDoS rate-limiting, or oversized payload."""
        clean_mode = mode.strip().lower() or "all"
        if clean_mode not in ("geo", "ip", "ddos", "payload", "all"):
            msg = f"Unknown simulation mode '{mode}'. Use: geo, ip, ddos, payload, or all."
            if self._output is None:
                self._emit(Colors.err(msg))
            return False, [msg]

        lines: list[str] = []
        ok = True

        if clean_mode in ("geo", "all"):
            code = country.strip().upper() or "KP"
            lines.append(f"─── Simulation: GeoIP Filter (X-Country-Code: {code}) ───")
            res_geo = self.client.get(
                "/api/chat/health", headers={"X-Country-Code": code}, timeout=5
            )
            if res_geo is None:
                ok = False
                lines.append("[GeoIP] Request failed: unable to reach Reverse Proxy.")
            else:
                if res_geo.status_code == 403:
                    verdict = "BLOCKED (403)"
                elif res_geo.status_code == 200:
                    verdict = "ALLOWED (200)"
                    if code in ("KP", "RU", "IR", "BLOCKED"):
                        ok = False
                else:
                    verdict = f"ERROR ({res_geo.status_code})"
                    ok = False
                lines.append(f"[GeoIP] GET /api/chat/health (X-Country-Code={code}) ➔ {verdict}")
                lines.append(f"        Response: {res_geo.text.strip()}")

        if clean_mode in ("ip", "all"):
            lines.append("─── Simulation: IP Blacklist (X-Simulate-Blocked-IP: 1) ───")
            res_ip = self.client.get(
                "/api/ai/health", headers={"X-Simulate-Blocked-IP": "1"}, timeout=5
            )
            if res_ip is None:
                ok = False
                lines.append("[IP Block] Request failed: unable to reach Reverse Proxy.")
            else:
                verdict = (
                    "BLOCKED (403)"
                    if res_ip.status_code == 403
                    else f"STATUS ({res_ip.status_code})"
                )
                if res_ip.status_code != 403:
                    ok = False
                lines.append(f"[IP Block] GET /api/ai/health (X-Simulate-Blocked-IP=1) ➔ {verdict}")
                lines.append(f"           Response: {res_ip.text.strip()}")

        if clean_mode in ("ddos", "all"):
            lines.append(
                "─── Simulation: DDoS Burst (25 concurrent requests -> /api/ai/health) ───"
            )
            with ThreadPoolExecutor(max_workers=10) as pool:
                responses = list(
                    pool.map(lambda _: self.client.get("/api/ai/health", timeout=3), range(25))
                )
            valid = [r for r in responses if r is not None]
            if not valid:
                ok = False
                lines.append("[DDoS Burst] Request failed: unable to reach Reverse Proxy.")
            else:
                c200 = sum(1 for r in valid if r.status_code == 200)
                c429 = sum(1 for r in valid if r.status_code == 429)
                if c429 == 0:
                    ok = False
                lines.append(
                    f"[DDoS Burst] 25 concurrent requests ➔ {c200} allowed (200), {c429} throttled (429)"
                )
                sample_429 = next((r.text.strip() for r in valid if r.status_code == 429), "")
                if sample_429:
                    lines.append(f"             429 Payload: {sample_429}")

        if clean_mode in ("payload", "all"):
            lines.append("─── Simulation: Oversized Payload (>5MB -> HTTP 413) ───")
            oversized_body = b"A" * (5 * 1024 * 1024 + 1024)
            res_big = self.client.post_raw(
                "/api/chat/auth/register",
                oversized_body,
                content_type="application/json",
                timeout=10,
            )
            if res_big is None:
                ok = False
                lines.append("[Payload >5M] Request failed: unable to reach Reverse Proxy.")
            else:
                verdict = (
                    "REJECTED (413)"
                    if res_big.status_code == 413
                    else f"STATUS ({res_big.status_code})"
                )
                if res_big.status_code != 413:
                    ok = False
                lines.append(f"[Payload >5M] POST 5.01MB -> /api/chat/auth/register ➔ {verdict}")
                lines.append(f"              Response: {res_big.text.strip()}")

        if self._output is None:
            for line in lines:
                self._emit(line)
        return ok, lines

    def test_security(self) -> bool:
        """Runs the complete security test suite."""
        h_ok = self.test_security_headers()
        a_ok = self.test_access_control()
        r_ok = self.test_rate_limiting()
        return h_ok and a_ok and r_ok

    def run_all(
        self,
        step_wait: Callable[[int, int, str], bool] | None = None,
        on_step_start: Callable[[int, int, str], None] | None = None,
        on_step_end: Callable[[int, int, str, bool, str], None] | None = None,
    ) -> bool:
        """Runs the entire suite of verification tests, with optional step hooks."""
        if on_step_start is None:
            self._emit(
                f"Target Proxy HTTPS URL: {Colors.CYAN}{self.config.https_url}{Colors.RESET}"
            )
            self._emit(f"Target Proxy HTTP URL:  {Colors.CYAN}{self.config.http_url}{Colors.RESET}")

        steps: list[tuple[str, Callable[[], bool], str]] = [
            (
                "Redirección HTTP -> HTTPS (301)",
                self.test_http_redirect,
                f"curl -i {self.config.http_url}/api/chat/health",
            ),
            (
                "Endpoint Raíz del Gateway (HTTPS)",
                self.test_gateway_root,
                f"curl -k -i {self.config.full_https_url}/",
            ),
            (
                "Flujo de Chat (/api/chat/)",
                self.test_chat_service,
                f'curl -k -H "X-Country-Code: AR" {self.config.full_https_url}/api/chat/users',
            ),
            (
                "Microservicio de IA (/api/ai/)",
                self.test_ai_service,
                f"curl -k -X POST {self.config.full_https_url}/api/ai/generate "
                '-H "Content-Type: application/json" -d \'{"prompt":"Que es un reverse proxy?"}\'',
            ),
            (
                "Cabeceras de Seguridad y Hardening",
                self.test_security_headers,
                f"curl -k -I {self.config.full_https_url}/",
            ),
            (
                "Control de Acceso Perimetral (403)",
                self.test_access_control,
                f'curl -k -i -H "X-Country-Code: KP" {self.config.full_https_url}/api/chat/health',
            ),
            (
                "Rate Limiting (429)",
                self.test_rate_limiting,
                f'seq 1 20 | xargs -P10 -I{{}} curl -sk -o /dev/null -w "%{{http_code}}\\n" '
                f"{self.config.full_https_url}/api/ai/health | sort | uniq -c",
            ),
        ]
        total = len(steps)
        results: list[tuple[str, bool]] = []
        aborted = False

        for idx, (name, fn, manual_cmd) in enumerate(steps, start=1):
            if on_step_start is not None:
                on_step_start(idx, total, name)
            self._emit(f"\n[{idx}/{total}] {name}")
            passed = fn()
            if on_step_end is not None:
                on_step_end(idx, total, name, passed, manual_cmd)
            else:
                self._emit(f"Probar manual: {manual_cmd}")
            results.append((name, passed))

            if step_wait is not None and idx < total:
                next_name = steps[idx][0]
                if not step_wait(idx, total, next_name):
                    aborted = True
                    self._emit(
                        Colors.warn(
                            f"Ejecución detenida por el usuario tras el paso {idx}/{total}."
                        )
                    )
                    break

        self._emit(Colors.header("Resumen de Resultados"))
        all_passed = not aborted
        for name, passed in results:
            badge = Colors.ok("APROBADO") if passed else Colors.err("FALLÓ")
            self._emit(f"  {name:<36} {badge}")
            if not passed:
                all_passed = False

        self._emit(f"\n{Colors.BOLD}{'=' * 40}{Colors.RESET}")
        if aborted:
            self._emit(Colors.warn(f"Suite cancelada ({len(results)}/{total} ejecutados)."))
        elif all_passed:
            self._emit(Colors.ok("Todas las pruebas end-to-end del proxy pasaron correctamente."))
        else:
            self._emit(Colors.err("Algunas pruebas fallaron. Revisá los logs con /audit."))
        return all_passed
