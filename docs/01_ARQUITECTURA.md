# Arquitectura y tecnologías

## Diagrama de componentes

El tráfico externo ingresa exclusivamente por `reverse-proxy` (puertos `80` y `443` publicados en el host). Los microservicios `chat-service` y `ai-service` escuchan únicamente en el puerto interno `8000` dentro de la red bridge `app-network`, sin puertos expuestos hacia el exterior.

```mermaid
flowchart LR
    C["Cliente (CLI / TUI / HTTP)"] -->|"HTTP :80 (301) / HTTPS & WSS :443"| RP["reverse-proxy (Nginx)"]

    subgraph docker_net["Red interna Docker: app-network (bridge)"]
        RP -->|"/api/chat/* (HTTP)"| CHAT["chat-service :8000"]
        RP -->|"/api/chat/ws/* (WS)"| CHAT
        RP -->|"/api/ai/* (HTTP)"| AI["ai-service :8000"]
        CHAT -->|"POST http://ai-service:8000/generate"| AI
        CHAT <--> DB[("SQLite (volumen chat_data)")]
    end

    AI -->|"HTTPS :443"| LLM["Groq / OpenRouter (o fallback offline)"]
```

## Flujo general de comunicación

1. Un cliente externo realiza una solicitud a `http://localhost` (puerto `80`) o `https://localhost` (puerto `443`).
2. Si llega por HTTP, Nginx responde `301 Moved Permanently` redirigiendo a HTTPS.
3. En HTTPS (`443`), Nginx negocia TLS, evalúa las reglas de control de acceso, aplica límites de tasa y tamaño de cuerpo, e inyecta las cabeceras de contexto del cliente.
4. Nginx reenvía la petición en HTTP/1.1 (o WebSocket `WS`) por la red interna `app-network` al microservicio correspondiente.
5. Cuando un usuario invoca `/ai` en una sala de chat, `chat-service` se comunica directamente con `ai-service` a través de `app-network` sin pasar nuevamente por el proxy.

## Tecnologías y responsabilidades

| Componente | Tecnologías principales | Responsabilidad en la arquitectura |
| :--- | :--- | :--- |
| **`reverse-proxy`** | Nginx `1.27-alpine`, OpenSSL | Puerta de enlace única expuesta al host (`80`/`443`). Centraliza terminación TLS, redirección HTTPS, hardening, control de acceso (`403`), rate limiting (`429`), enrutamiento HTTP/WSS, respuestas de error en JSON y logs de auditoría. |
| **`chat-service`** | Python 3.12, Flask, Flask-SQLAlchemy, Flask-Sock, SQLite (modo WAL) | Microservicio *stateful* de mensajería en tiempo real. Gestiona registro de usuarios, salas de chat, historial persistido en el volumen `chat_data`, directivas de sala (`/ai`, `/invite`, etc.) y difusión por WebSockets. |
| **`ai-service`** | Python 3.12, Flask, `requests` | Microservicio *stateless* de completado de texto. Integra proveedores LLM externos (**Groq** / **OpenRouter**) sobre HTTPS y ofrece un modo *fallback* determinístico si no hay API key, está forzado el modo offline o falla el proveedor. |
| **CLI / TUI (`cli.py`)** | Python 3.12, `requests`, `websockets`, `rich`, `textual` | Herramienta de operación y verificación. Administra contenedores vía Docker Compose, ejecuta pruebas E2E, simula ataques/bloqueos, inspecciona cabeceras/logs y provee clientes interactivos de chat e IA. La interfaz está en español, manteniendo en inglés los términos técnicos. |
| **Orquestación y red** | Docker, Docker Compose | Aislamiento de procesos, red interna `app-network` con DNS embebido, *health checks* y persistencia en volumen nombrado `chat_data`. |
| **Calidad y testing** | `pytest`, `ruff`, `pyright` | Pruebas unitarias y de componentes (`tests/`), formateo, linting y verificación estática de tipos. |
