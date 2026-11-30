# Proxy reverso y gestión del tráfico

## Proxy directo vs. Proxy reverso
- **Definición:**
  - **Proxy directo (*Forward Proxy*):** intermediario del lado del **cliente** que gestiona sus salidas hacia Internet (filtrado corporativo, caché).
  - **Proxy reverso (*Reverse Proxy*):** intermediario del lado del **servidor** que recibe las peticiones externas y las reenvía a servidores internos (*upstreams*).
- **¿Para qué sirve?:** oculta la topología interna, unifica el punto de entrada y centraliza TLS, control de acceso, rate limiting, auditoría y manejo de fallas.
- **Aplicación en el proyecto:** `reverse-proxy` expone una única interfaz (`https://localhost`) frente a dos microservicios independientes.

## Terminación TLS (TLS Termination)
- **Definición:** el proxy descifra el tráfico HTTPS/WSS entrante en el borde y lo reenvía al backend en HTTP/WS plano sobre la red interna.
- **¿Para qué sirve?:** centraliza la gestión de certificados, evita duplicar configuración TLS en cada microservicio y descarga el costo criptográfico de los backends.
- **Aplicación en el proyecto:** Nginx termina TLS en el puerto `443` y se comunica por HTTP (`http://chat_backend/`, `http://ai_backend/`) con Flask dentro de `app-network`. Ese tramo interno **no está cifrado** (ver [Redes](03_REDES.md#docker-networks-aislamiento-de-contenedores-y-port-mapping)).

```mermaid
flowchart LR
    C["Cliente"] -->|"HTTPS / WSS (TLSv1.2/1.3)<br/>Puerto 443"| N["Nginx (terminación TLS)<br/>descifra, aplica políticas, audita"]
    N -->|"HTTP / WS interno<br/>+ X-Forwarded-Proto: https"| B["chat-service / ai-service<br/>Puerto 8000"]
```

## Enrutamiento HTTP y Upstreams
- **Definición:** el **enrutamiento HTTP** dirige cada solicitud al backend según su ruta, host o método. Un **upstream** es la definición lógica de un grupo de servidores destino en Nginx.
- **Aplicación en el proyecto:** `nginx/conf.d/proxy.conf` define `upstream chat_backend` y `upstream ai_backend` con `keepalive 32`, y enruta por prefijo (`location /api/chat/`, `location /api/chat/ws/`, `location /api/ai/`). La barra final en `proxy_pass http://chat_backend/;` elimina el prefijo `/api/chat/` al reenviar la URI.

## Cabeceras HTTP y preservación de contexto
- **Definición:** al atravesar un proxy, la conexión TCP hacia el backend proviene de la IP de Nginx, por lo que éste inyecta cabeceras con el contexto original:
  - `Host`: nombre de host solicitado por el cliente.
  - `X-Real-IP`: IP directa del cliente que se conectó al proxy (`$remote_addr`).
  - `X-Forwarded-For`: lista encadenada de IPs por las que pasó la solicitud (`$proxy_add_x_forwarded_for`).
  - `X-Forwarded-Proto`: esquema original (`http` o `https`, vía `$scheme`), esencial con terminación TLS.
  - `X-Country-Code`: cabecera propagada en este proyecto para demostrar auditoría y geo-bloqueo simulado.
- **Advertencia de seguridad:** las cabeceras `X-Forwarded-*` (y cualquier cabecera del cliente) pueden ser falsificadas si el cliente accede directamente al backend o si el proxy no las sobrescribe. **Solo deben interpretarse cuando provienen de proxies confiables**; aquí el aislamiento de `app-network` hace que el único camino hacia los backends sea Nginx.
- **Ejemplo (`nginx/conf.d/proxy_headers.inc`):**
  ```nginx
  proxy_set_header Host $host;
  proxy_set_header X-Real-IP $remote_addr;
  proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
  proxy_set_header X-Forwarded-Proto $scheme;
  proxy_set_header X-Country-Code $http_x_country_code;
  ```
  Ambos microservicios leen estas cabeceras en `get_proxy_metadata()` y las devuelven en sus respuestas JSON para demostrar la trazabilidad extremo a extremo.

## Rate Limiting vs. Load Balancing
Son mecanismos distintos: el primero **limita solicitudes**; el segundo **distribuye carga** entre instancias.

- **Rate Limiting *(implementado)*:** limita la frecuencia de solicitudes por cliente (IP) para mitigar abusos, fuerza bruta o ráfagas tipo DoS y proteger recursos costosos.
  - Nginx usa el algoritmo *leaky bucket*: `limit_req_zone` por `$binary_remote_addr` (10 MB de memoria compartida ≈ 160.000 IPs) y responde `429` (`limit_req_status 429`).
  - `/api/chat/` y `/api/chat/ws/`: `10 req/s` con `burst=20 nodelay`.
  - `/api/ai/`: `5 req/s` con `burst=10 nodelay` (más estricto para proteger la cuota del proveedor LLM).
- **Load Balancing *(concepto complementario, no activo)*:** reparte el tráfico entre **múltiples instancias** de un backend (*round-robin*, *least_conn*, *ip_hash*) para escalar y tolerar caídas.
  - **Estado:** aunque se usan bloques `upstream`, `docker-compose.yml` ejecuta una única instancia de cada servicio. Para balancear habría que agregar réplicas y entradas `server` en el `upstream`.

## Control de acceso perimetral
- **Definición:** evaluación centralizada de reglas en el borde para permitir o denegar solicitudes antes de llegar a los microservicios.
- **Aplicación en el proyecto:** en `nginx/conf.d/proxy.conf` se combinan, mediante `map` y `geo`, tres criterios unificados en `$deny_access`:
  1. **Geo-bloqueo simulado:** cabecera `X-Country-Code` con valores `KP`, `RU`, `IR` o `BLOCKED` (insensible a mayúsculas). *Es una simulación basada en cabecera para pruebas locales; en producción se integraría una base GeoIP sobre la IP real.*
  2. **Lista negra de IPs (`geo $remote_addr`):** bloquea `198.51.100.1` y `203.0.113.1` (rangos de documentación RFC 5737).
  3. **Simulación de IP bloqueada:** cabecera `X-Simulate-Blocked-IP` con valor `1` o `true`.

  Cualquier coincidencia devuelve `403 Forbidden` en JSON sin llegar al upstream.

## Logs de auditoría
- **Definición:** registro estructurado de eventos de acceso y seguridad que permite reconstruir quién accedió, cuándo, con qué protocolo y con qué resultado.
- **Precisión técnica:** la auditoría **no es una funcionalidad automática de Nginx**; se implementa definiendo explícitamente `log_format` y `access_log` con las variables relevantes.
- **Aplicación en el proyecto (`nginx/nginx.conf`):** el formato `audit_log` se envía a `/var/log/nginx/access.log` (enlazado a `stdout` en la imagen oficial; se consulta con `docker compose logs` o `python3 cli.py audit`):
  ```nginx
  log_format audit_log '$remote_addr - [$time_local] "$request" '
                       'status=$status bytes=$body_bytes_sent '
                       'rt=$request_time urt="$upstream_response_time" '
                       'ssl="$ssl_protocol/$ssl_cipher" '
                       'country="$http_x_country_code" '
                       'ua="$http_user_agent"';
  ```

## Códigos de estado HTTP relevantes

| Código | Significado | Aplicación en el proyecto |
| :--- | :--- | :--- |
| **`301`** | *Moved Permanently* | Redirección HTTP (`80`) → HTTPS (`443`) y normalización de `/api/chat` → `/api/chat/` y `/api/ai` → `/api/ai/`. **Diferencia con `308`:** con `301` los clientes pueden cambiar `POST` a `GET` al seguir la redirección; **`308 Permanent Redirect`** obliga a preservar método y cuerpo. |
| **`403`** | *Forbidden* | Nginx lo devuelve en JSON ante una violación de la política de acceso. `chat-service` también lo devuelve si un `sender` publica en una sala de la que no es participante. |
| **`413`** | *Payload Too Large* | Nginx, cuando el cuerpo supera `client_max_body_size 5M;`. |
| **`429`** | *Too Many Requests* | Nginx, al superar la zona de rate limiting (`chat_limit` o `ai_limit`). |
| **`502`** | *Bad Gateway* | Nginx, cuando el upstream está caído, rechaza la conexión o responde algo inválido (demostrable con `python3 cli.py stop ai-service`). |
| **`503`** | *Service Unavailable* | Nginx tiene un `error_page 503` con respuesta JSON controlada para cuando un servicio no está disponible temporalmente. |
| **`504`** | *Gateway Timeout* | Nginx, cuando el upstream no responde dentro de `proxy_read_timeout`. |
