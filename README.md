# Proxy Reverso con Nginx

Implementación de un **Proxy Reverso** con **Nginx** como único punto de entrada expuesto al exterior. Centraliza terminación TLS, redirección HTTPS, control de acceso, rate limiting, auditoría y enrutamiento HTTP/WebSocket hacia dos microservicios internos aislados en Docker (`chat-service` y `ai-service`).

---

## Arquitectura

```mermaid
flowchart LR
    C["Cliente"] -->|"HTTP :80 (301) / HTTPS & WSS :443"| RP["reverse-proxy (Nginx)"]

    subgraph docker_net["Red interna: app-network"]
        RP -->|"/api/chat/* y /api/chat/ws/*"| CHAT["chat-service :8000"]
        RP -->|"/api/ai/*"| AI["ai-service :8000"]
        CHAT -->|"POST /generate"| AI
        CHAT <--> DB[("SQLite (chat_data)")]
    end

    AI -->|"API HTTPS"| LLM["Groq / OpenRouter (o fallback offline)"]
```

- **`reverse-proxy` (Nginx)**: puerta de enlace única hacia el exterior. Recibe todo el tráfico de clientes, aplica políticas de seguridad y reenvía las solicitudes a los servicios internos.
- **`chat-service` (Flask + SQLAlchemy + WebSockets)**: microservicio stateful de mensajería en tiempo real con persistencia en SQLite (volumen `chat_data`). Se comunica internamente con `ai-service` cuando un usuario invoca a la IA desde una sala.
- **`ai-service` (Flask)**: microservicio stateless que integra proveedores LLM (**Groq** / **OpenRouter**) y provee una respuesta determinística de respaldo si no hay conexión o API key.
- **CLI / TUI (`cli.py`)**: herramienta de operación y pruebas para administrar el stack Docker, validar las políticas del proxy y consumir los servicios.

---

## Proxy Reverso (Nginx)

Configurado en `nginx/nginx.conf` y `nginx/conf.d/`, el proxy concentra toda la lógica perimetral para que los microservicios permanezcan aislados dentro de `app-network` sin puertos publicados hacia el host:

- **Arranque y disponibilidad**: `reverse-proxy` es el único contenedor con puertos expuestos (`80` y `443`). En Docker Compose depende de que `chat-service` y `ai-service` superen sus healthchecks (`service_healthy`) antes de iniciar, evitando enrutar tráfico hacia backends todavía no disponibles.
- **Redirección HTTP y terminación TLS**: todo tráfico recibido en el puerto `80` recibe un `301 Moved Permanently` hacia HTTPS. En el puerto `443`, Nginx realiza la terminación `TLSv1.2`/`TLSv1.3` usando un certificado autofirmado generado en el build (`localhost` / `127.0.0.1`), descargando a los backends del cifrado.
- **Hardening**: oculta la versión de Nginx (`server_tokens off`), limita el tamaño máximo del payload entrante a `5M` (respondiendo `413 Payload Too Large` en JSON si se supera) e inyecta cabeceras de seguridad (`X-Frame-Options`, `X-Content-Type-Options`, `X-XSS-Protection`, `Referrer-Policy`) en todas las respuestas.
- **Control de acceso perimetral (`403 Forbidden`)**: evalúa cada petición antes de enrutarla. Bloquea solicitudes cuyo encabezado `X-Country-Code` coincida con `{KP, RU, IR, BLOCKED}`, las que provengan de las IPs `198.51.100.1` o `203.0.113.1`, o las que incluyan la cabecera de prueba `X-Simulate-Blocked-IP: 1`.
- **Rate limiting (`429 Too Many Requests`)**: aplica límites diferenciados por IP según el costo del backend: `10 req/s` (burst `20`) para `/api/chat/` y `/api/chat/ws/`, y `5 req/s` (burst `10`) para `/api/ai/`.
- **Aislamiento de fallas y errores gestionados (`502/503/504`)**: si uno de los microservicios internos cae o no responde a tiempo, Nginx permanece operativo y devuelve una respuesta JSON controlada (`502 Bad Gateway`, `503 Service Unavailable` o `504 Gateway Timeout`) en lugar de exponer páginas HTML por defecto, mientras el resto de los servicios sigue funcionando.
- **Reenvío de cabeceras y auditoría**: inyecta `Host`, `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto` y `X-Country-Code` hacia los upstreams para preservar el contexto del cliente original. Además, registra cada solicitud en formato `audit_log` con IP origen, código de estado, protocolo TLS, país y latencias de proxy y upstream.

### Enrutamiento

| Ruta pública | Destino interno | Notas |
| :--- | :--- | :--- |
| `/` | Respuesta directa de Nginx | JSON con estado del gateway y rutas habilitadas |
| `/api/chat/` | `chat-service:8000/` | HTTP/1.1 con `keepalive` |
| `/api/chat/ws/` | `chat-service:8000/ws/` | Proxy WebSocket (`Upgrade`, timeouts de `3600s`) |
| `/api/ai/` | `ai-service:8000/` | HTTP/1.1 con timeouts extendidos (`60s`) para LLM |

*(Las rutas `/api/chat` y `/api/ai` sin barra final redirigen con `301` a su versión con `/`)*.

---

## Microservicios y API

### `chat-service` (`/api/chat/`)

| Método y ruta | Función |
| :--- | :--- |
| `GET /health` | Estado del servicio |
| `POST /auth/register` | Registra u obtiene un usuario (`username`) |
| `GET /users` / `GET /users/<username>` | Lista usuarios o consulta un perfil |
| `POST /conversations` | Crea una sala entre usuarios registrados |
| `GET /users/<username>/conversations` | Lista salas del usuario con sus últimos mensajes |
| `POST /conversations/<id>/participants` | Agrega un usuario a una sala |
| `GET /conversations/<id>/messages?limit=50` | Obtiene historial de mensajes (`1..100`) |
| `POST /conversations/<id>/messages` | Envía un mensaje (con broadcast WS) o ejecuta una directiva |
| `WS /api/chat/ws/conversations/<id>` | Suscripción en tiempo real a los eventos de la sala |

**Directivas disponibles en el chat**: `/title <nombre>`, `/members`, `/invite <usuario>`, `/ai <pregunta>` (alias `@ai`, `/ask`, `/@ai`), `/leave`, `/clear` y `/help`.

### `ai-service` (`/api/ai/`)

| Método y ruta | Función |
| :--- | :--- |
| `GET /health` | Estado del servicio, proveedor activo y disponibilidad de API key |
| `GET /info` | Configuración activa y metadatos recibidos del proxy |
| `POST /generate` | Genera texto a partir de `prompt` (opcionales: `system_prompt`, `model`, `temperature`) |

Si `AI_API_KEY` no está definida, `AI_OFFLINE_MODE=true` o falla la API externa, responde con un mensaje determinístico (`is_fallback: true`).

---

## Estructura del proyecto

```text
.
├── nginx/             # Dockerfile, generación de certificados TLS y configuración del proxy
├── services/
│   ├── chat_service/  # Microservicio de chat (REST, WebSockets y SQLite)
│   └── ai_service/    # Microservicio de completado LLM con fallback offline
├── cli/               # Cliente HTTP/WSS, control Docker, suite de pruebas y TUI
├── tests/             # Tests unitarios y de componentes
├── docker-compose.yml
└── cli.py
```

---

## Instalación, configuración y uso

### Requisitos
- Docker y Docker Compose (`docker compose`)
- Python 3.12+

### Variables de entorno

Copiar `.env.example` a `.env` si se desea personalizar la configuración:

| Variable | Por defecto | Descripción |
| :--- | :--- | :--- |
| `PROXY_HTTP_PORT` / `PROXY_HTTPS_PORT` | `80` / `443` | Puertos publicados por Nginx en el host (usar `8080`/`8443` si están ocupados) |
| `AI_PROVIDER` | `groq` | Proveedor LLM (`groq` u `openrouter`) |
| `AI_API_KEY` | — | Clave de API del proveedor (opcional; sin ella opera en modo fallback) |
| `AI_MODEL` | Según proveedor | Modelo LLM a utilizar |
| `AI_OFFLINE_MODE` | `false` | Fuerza respuestas offline sin llamadas externas |
| `AI_TIMEOUT_SECONDS` | `10.0` | Timeout para llamadas al proveedor LLM |
| `CHAT_DB_PATH` | `/app/data/chat.db` | Ruta del archivo SQLite dentro del contenedor |

Variables opcionales para `cli.py`:
- `PROXY_HOST`: host o URL del proxy a consultar (por defecto `localhost`).
- `PROXY_NGROK_SKIP_WARNING`: si vale `true`/`1` (o si `PROXY_HOST` incluye `ngrok`), agrega `ngrok-skip-browser-warning: true`.

### Puesta en marcha

```bash
# 1. Instalar dependencias locales (CLI y tests)
pip install -r requirements.txt

# 2. (Opcional) Crear archivo de entorno
cp .env.example .env

# 3. Construir y levantar los contenedores
python3 cli.py up --build

# 4. Ejecutar la suite E2E contra el proxy
python3 cli.py test
```

Para abrir la interfaz interactiva en terminal (TUI), ejecutar sin argumentos:

```bash
python3 cli.py
```

### Comandos principales de la CLI

| Comando | Descripción |
| :--- | :--- |
| `python3 cli.py up --build` / `down` / `status` | Levanta, detiene o muestra el estado del stack Docker |
| `python3 cli.py stop <servicio>` / `start <servicio>` | Da de baja o vuelve a levantar un único backend (`chat-service` o `ai-service`) sin tirar Nginx |
| `python3 cli.py health` | Verifica en paralelo el estado de Gateway, `chat-service` y `ai-service` (útil para demostrar aislamiento de fallas y `502`) |
| `python3 cli.py test` | Ejecuta la suite completa de verificación E2E contra el proxy |
| `python3 cli.py redirect` / `gateway` | Verifica la redirección `80 -> 443` y el endpoint raíz `GET /` |
| `python3 cli.py security` | Prueba cabeceras de seguridad, bloqueos `403` y rate limiting `429` |
| `python3 cli.py headers AR` | Muestra el handshake TLS y las cabeceras reenviadas por Nginx hacia los backends |
| `python3 cli.py simulate all --country KP` | Simula bloqueo por país (`geo`), IP bloqueada (`ip`), ráfaga (`ddos`) y payload >5 MB (`payload` -> `413`) |
| `python3 cli.py audit --tail 25` | Muestra las últimas entradas del log de auditoría de Nginx |
| `python3 cli.py chat -u marcos` | Abre el cliente interactivo de chat |
| `python3 cli.py ai "Qué es un reverse proxy?"` | Envía una consulta directa a `ai-service` |

### Verificación y tests

```bash
./check.sh          # Ejecuta formato, lint (ruff), typecheck (pyright) y pytest
```

También disponibles vía `Makefile`: `make check`, `make format`, `make lint`, `make typecheck` y `make test`.

---

## Conceptos clave

- **HTTP vs. HTTPS**: **HTTP** transmite solicitudes y respuestas en texto plano, por lo que cualquier intermediario en la red puede leer o modificar el tráfico. **HTTPS** es HTTP encapsulado dentro de una conexión **TLS**, protegiendo los datos en tránsito. Por eso el proxy redirige automáticamente todo tráfico del puerto `80` (HTTP) al `443` (HTTPS) con `301 Moved Permanently`.
- **TLS (Transport Layer Security)**: protocolo criptográfico (sucesor de SSL) que brinda tres garantías: **confidencialidad** (el tráfico viaja cifrado), **integridad** (detecta manipulaciones en tránsito) y **autenticación** (verifica la identidad del servidor). En esta arquitectura Nginx realiza **terminación TLS**: descifra las conexiones en el borde y se comunica en HTTP simple con los microservicios dentro de la red privada de Docker, simplificando su configuración y centralizando la seguridad.
- **¿Por qué se usan certificados digitales?**: durante el *TLS handshake*, el servidor presenta un certificado X.509 que asocia su identidad (por ejemplo, `localhost` o un dominio público) con su clave pública. Sin un certificado, un atacante podría interceptar la conexión (*Man-in-the-Middle*) y hacerse pasar por el servidor. En producción los certificados los firma una **Autoridad Certificadora (CA)** confiable (como Let's Encrypt); en este entorno local se genera un **certificado autofirmado** para cifrar el tráfico sin depender de un dominio público.
- **Proxy Reverso**: intermediario ubicado del lado del servidor que recibe las peticiones de los clientes y las distribuye hacia servicios internos ocultos. A diferencia de un *proxy directo* (que protege o filtra a los clientes hacia Internet), el proxy reverso protege y desacopla los servidores: oculta su topología, centraliza TLS, aplica control de acceso (`403`), rate limiting (`429`), auditoría y responde errores gestionados (`502/503/504`) si un backend falla.
- **WebSockets (`WS` / `WSS`)**: protocolo que permite comunicación bidireccional y persistente sobre una única conexión TCP (usado en el chat en tiempo real). Comienza con una negociación HTTP (`Upgrade: websocket`) y, cuando corre sobre TLS, utiliza el esquema `WSS`. Nginx debe reenviar explícitamente las cabeceras `Upgrade` y `Connection` y mantener timeouts extendidos para no cerrar sesiones activas.
