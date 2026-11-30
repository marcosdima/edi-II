# Comunicación y disponibilidad

## WebSockets (WS y WSS), HTTP Upgrade y conexiones persistentes
- **Definición:** **WebSocket** es un protocolo sobre TCP que provee comunicación **bidireccional (*full-duplex*) y persistente** sobre una única conexión, evitando el *polling* repetitivo de HTTP.
- **HTTP Upgrade:** toda sesión WebSocket inicia con una petición HTTP/1.1 con `Upgrade: websocket` y `Connection: Upgrade`. Si el servidor acepta, responde `101 Switching Protocols` y la misma conexión TCP pasa a tramas WebSocket.
- **`WS` vs. `WSS`:** `WS` corre sobre TCP sin cifrar; `WSS` encapsula la negociación y las tramas dentro de una conexión **TLS**. La negociación inicial sigue siendo HTTP; lo que cambia es que ocurre dentro del túnel TLS.
- **Aplicación en el proyecto:** el chat en tiempo real se conecta por `wss://localhost/api/chat/ws/conversations/<id>`. Nginx termina TLS, reenvía las cabeceras de upgrade en HTTP/1.1 hacia `http://chat_backend/ws/` y extiende los timeouts a `3600s` para no cerrar salas activas.

```mermaid
sequenceDiagram
    participant C as Cliente (WSS)
    participant N as Nginx (:443)
    participant S as chat-service (:8000)

    C->>N: TLS Handshake + GET /api/chat/ws/conversations/1<br/>Upgrade: websocket, Connection: Upgrade
    N->>S: GET /ws/conversations/1 (HTTP/1.1 plano)<br/>Upgrade: websocket, Connection: upgrade
    S-->>N: 101 Switching Protocols
    N-->>C: 101 Switching Protocols (sobre TLS)
    Note over C,S: Conexión persistente bidireccional<br/>(WSS cliente-Nginx / WS Nginx-backend)
    S-->>N: Broadcast JSON de nuevos mensajes
    N-->>C: Entrega en tiempo real (cifrada por TLS)
```

## Timeouts
- **Definición:** límites máximos de espera para establecer conexión, enviar datos o leer respuestas antes de abortar y liberar recursos.
- **¿Para qué sirve?:** evita que conexiones colgadas o backends lentos agoten los *workers* del proxy.
- **Aplicación en el proyecto:**
  - `/api/chat/ws/`: `proxy_read_timeout 3600s;` y `proxy_send_timeout 3600s;` para sostener WebSockets.
  - `/api/ai/`: `proxy_connect_timeout 10s;`, `proxy_read_timeout 60s;`, `proxy_send_timeout 60s;` por la latencia de los LLM. Internamente, `ai-service` usa `AI_TIMEOUT_SECONDS=10.0` hacia el proveedor externo y `chat-service` usa `15s` al consultar a `ai-service`.
  - `/api/chat/`: valores por defecto de Nginx (`60s`).

## CORS (Cross-Origin Resource Sharing) *(concepto complementario, no configurado)*
- **Definición:** mecanismo basado en cabeceras (`Access-Control-Allow-Origin`, etc.) con el que un servidor indica a los **navegadores** qué orígenes pueden leer sus respuestas desde JavaScript (relaja la *Same-Origin Policy*).
- **Precisión técnica:** **CORS no es un mecanismo de seguridad ni de autenticación del backend.** Solo lo aplican los navegadores; `curl`, scripts o atacantes lo ignoran.
- **Estado en el proyecto:** no hay cabeceras CORS en Nginx ni en Flask porque los clientes son herramientas CLI/TUI en Python. Si se agregara un frontend web en otro origen, Nginx sería un lugar adecuado para gestionarlas, incluidas las solicitudes *preflight* (`OPTIONS`).

## Autenticación y autorización
- **Definición:**
  - **Autenticación (*AuthN*):** verificar **quién** es el usuario o cliente (contraseñas, JWT, OAuth2, certificados de cliente).
  - **Autorización (*AuthZ*):** verificar **qué puede hacer** ese usuario sobre un recurso.
- **Precisión técnica:** **HTTPS/TLS protege el transporte, pero no reemplaza la autenticación ni la autorización.** Que una petición viaje cifrada no demuestra quién es el usuario ni si puede operar sobre una sala.
- **Aplicación en el proyecto (modelo simplificado, académico):**
  - `POST /auth/register` registra o recupera un `username` **sin contraseñas ni tokens**; no hay autenticación criptográfica de usuarios.
  - `POST /conversations/<id>/messages` aplica una regla básica de autorización: verifica que `sender` sea participante (`ParticipantService.is_participant`) y responde `403` si no lo es.
  - En producción se incorporaría autenticación real (JWT/OAuth2) y autorización consistente en todos los endpoints REST y WebSocket.

## Health Checks, gestión de errores y disponibilidad
- **Definición:** un **Health Check** es una sonda periódica que verifica si un servicio está vivo y listo para recibir tráfico.
- **¿Para qué sirve?:** permite ordenar el arranque y detectar fallas tempranas.
- **Aplicación en el proyecto:**
  - Ambos microservicios exponen `GET /health` (`200 OK`).
  - En `docker-compose.yml`, `chat-service` y `ai-service` definen un `healthcheck` cada `10s` (`timeout: 3s`, `retries: 3`, `start_period: 5s`).
  - `reverse-proxy` declara `depends_on` con `condition: service_healthy` sobre ambos, para no arrancar mientras los backends se inicializan.
  - **Aislamiento de fallas:** si un backend se detiene luego del arranque (`python3 cli.py stop ai-service`), Nginx sigue operativo y devuelve `502 Bad Gateway` en JSON solo para el servicio caído, sin afectar al otro.
