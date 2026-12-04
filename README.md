# Proxy Reverso con Nginx

Arquitectura de microservicios protegida por un **proxy reverso con Nginx** como único punto de entrada expuesto al exterior. Nginx centraliza la seguridad perimetral, la gestión del tráfico y la observabilidad en el borde, mientras los servicios internos (`chat-service` y `ai-service`) permanecen aislados en una red privada de Docker.

Nginx gestiona:

- **Terminación TLS** (`TLSv1.2` / `TLSv1.3`) y redirección automática de HTTP (`80`) a HTTPS (`443`).
- **Enrutamiento HTTP y WebSocket (`WSS` → `WS`)** hacia ambos microservicios.
- **Políticas perimetrales:** control de acceso (`403`), rate limiting (`429`), límite de payload (`413`) y cabeceras de seguridad.
- **Errores controlados** en JSON (`502`, `503`, `504`) y **logs de auditoría**.

Una herramienta **CLI / TUI** (`cli.py`) permite administrar el stack Docker, ejecutar pruebas end-to-end, simular escenarios de bloqueo o carga e interactuar con ambos microservicios.

> Documentación técnica detallada: **[docs/INDEX.md](docs/INDEX.md)**

## Instalación

Requisitos: Python 3.12+ (3.10+ soportado) y Docker con Docker Compose (`docker compose`, necesario para el modo Servidor).

Instalación automática (crea `.venv`, actualiza `pip`, instala dependencias y genera `.env` si falta):

```bash
# Linux / WSL / Git Bash en Windows (agregá --dev para incluir pytest, ruff y pyright)
./scripts/setup.sh
```

En Windows nativo (PowerShell o CMD):

```powershell
# PowerShell (agregá -Dev para herramientas de desarrollo)
.\scripts\setup-windows.ps1
# o desde CMD:
scripts\setup-windows.bat
```

Instalación manual:

```bash
pip install -r requirements.txt
cp .env.example .env          # opcional
python3 cli.py up --build     # construye y levanta los contenedores
python3 cli.py test           # suite E2E contra el proxy
python3 cli.py                # abre la TUI (sin argumentos)
```

### Variables de entorno

| Variable | Por defecto | Descripción |
| :--- | :--- | :--- |
| `PROXY_HTTP_PORT` / `PROXY_HTTPS_PORT` | `80` / `443` | Puertos publicados por Nginx en el host (usar `8080`/`8443` si están ocupados) |
| `AI_PROVIDER` | `groq` | Proveedor LLM (`groq` u `openrouter`) |
| `AI_API_KEY` | — | Clave de API del proveedor (opcional; sin ella opera en modo fallback) |
| `AI_MODEL` | Según proveedor | Modelo LLM a utilizar |
| `AI_OFFLINE_MODE` | `false` | Fuerza respuestas offline sin llamadas externas |
| `AI_TIMEOUT_SECONDS` | `10.0` | Timeout para llamadas al proveedor LLM externo |
| `CHAT_DB_PATH` | `/app/data/chat.db` | Ruta del archivo SQLite dentro del contenedor |
| `AI_SERVICE_URL` | `http://ai-service:8000/generate` | URL interna usada por `chat-service` para consultar a `ai-service` |

Si `PROXY_HTTPS_PORT` es distinto de `443` (por ejemplo `8443`), la redirección `301` apunta al puerto estándar; conviene acceder directamente por `https://localhost:8443`.

Variables opcionales de `cli.py`: `PROXY_HOST` (host o URL del proxy, por defecto `localhost`) y `PROXY_NGROK_SKIP_WARNING` (`true`/`1`, o si `PROXY_HOST` incluye `ngrok`, agrega `ngrok-skip-browser-warning: true`).

## Comandos de la CLI

| Comando | Descripción |
| :--- | :--- |
| `python3 cli.py up --build` / `down` / `status` | Levanta, detiene o muestra el estado del stack |
| `python3 cli.py stop <servicio>` / `start <servicio>` | Baja o levanta un único backend (`chat-service` o `ai-service`) sin tirar Nginx |
| `python3 cli.py health` | Estado de Gateway, `chat-service` y `ai-service` |
| `python3 cli.py test` | Suite completa de verificación E2E |
| `python3 cli.py redirect` / `gateway` | Redirección `80 -> 443` (`301`) y endpoint raíz `GET /` |
| `python3 cli.py security` | Cabeceras de seguridad, bloqueos `403` y rate limiting `429` |
| `python3 cli.py headers AR` | Handshake TLS y cabeceras reenviadas hacia los backends |
| `python3 cli.py simulate all --country KP` | Simula bloqueo por país, IP bloqueada, ráfaga y payload > 5 MB (`413`) |
| `python3 cli.py audit --tail 25` | Últimas entradas del log de auditoría de Nginx |
| `python3 cli.py chat -u marcos` | Cliente interactivo de chat (REST + WSS) |
| `python3 cli.py ai "Qué es un reverse proxy?"` | Consulta directa a `ai-service` |

## Pruebas

```bash
./check.sh    # ruff (format + lint), pyright y pytest. También: make check | format | lint | typecheck | test
```

Equivalentes directos de la suite E2E (`-k` por el certificado autofirmado):

```bash
curl -i http://localhost/api/chat/health                                    # 301 -> HTTPS
curl -k -i https://localhost/                                               # 200 gateway
curl -k -H "X-Country-Code: AR" https://localhost/api/chat/users            # chat vía proxy
curl -k -X POST https://localhost/api/ai/generate \
  -H "Content-Type: application/json" -d '{"prompt":"Que es un reverse proxy?"}'
curl -k -I https://localhost/                                               # cabeceras de seguridad
curl -k -i -H "X-Country-Code: KP" https://localhost/api/chat/health        # 403
seq 1 20 | xargs -P10 -I{} curl -sk -o /dev/null -w "%{http_code}\n" \
  https://localhost/api/ai/health | sort | uniq -c                          # mezcla 200 / 429
openssl s_client -connect localhost:443 -servername localhost </dev/null 2>/dev/null \
  | openssl x509 -noout -subject -issuer -dates -ext subjectAltName         # certificado X.509
```
