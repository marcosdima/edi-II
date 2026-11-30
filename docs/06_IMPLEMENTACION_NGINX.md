# Implementación del proxy reverso con Nginx

La configuración del proxy se divide en tres archivos dentro de `nginx/`:

- **[`nginx/nginx.conf`](../nginx/nginx.conf):** configuración global (`worker_processes auto`, `worker_connections 1024`, optimizaciones TCP, `server_tokens off` y `log_format audit_log`).
- **[`nginx/conf.d/proxy.conf`](../nginx/conf.d/proxy.conf):** `upstream`, zonas `limit_req_zone`, reglas `map`/`geo` de control de acceso, servidores HTTP (`80`) y HTTPS (`443`), cabeceras de hardening, `error_page` en JSON y bloques `location`.
- **[`nginx/conf.d/proxy_headers.inc`](../nginx/conf.d/proxy_headers.inc):** cabeceras `proxy_set_header` reenviadas a los upstreams.

## Resumen de políticas configuradas

| Política | Implementación en Nginx | Efecto |
| :--- | :--- | :--- |
| **Redirección HTTPS** | `listen 80; return 301 https://$host$request_uri;` | Fuerza el uso de HTTPS en el acceso externo |
| **Terminación TLS** | `ssl_protocols TLSv1.2 TLSv1.3;` + certificado en `/etc/nginx/ssl/` | Cifra el tramo externo y descarga a los backends |
| **Hardening** | `server_tokens off;`, `client_max_body_size 5M;`, cabeceras `X-Frame-Options`, `X-Content-Type-Options`, `X-XSS-Protection`, `Referrer-Policy` | Oculta versión, limita payloads (`413`) y agrega cabeceras defensivas |
| **Control de acceso** | `map` (`X-Country-Code`, `X-Simulate-Blocked-IP`) + `geo` (`198.51.100.1`, `203.0.113.1`) | Bloquea tráfico no permitido con `403` JSON |
| **Rate Limiting** | `chat_limit` (`10r/s`, `burst=20`) y `ai_limit` (`5r/s`, `burst=10`), `limit_req_status 429` | Limita ráfagas por IP con `429` JSON |
| **Errores gestionados** | `error_page 403 413 429 502 503 504` con `location = /error_XXX { internal; }` | Respuestas JSON consistentes sin páginas HTML por defecto |
| **Auditoría** | `log_format audit_log` + `access_log /var/log/nginx/access.log audit_log;` | Registra IP, estado, latencias (`rt`, `urt`), TLS, país y User-Agent |

> **Nota sobre cabeceras de hardening:** `X-XSS-Protection` es una cabecera heredada (en desuso frente a `Content-Security-Policy`). `Strict-Transport-Security` (HSTS) se omite intencionalmente en este entorno local con certificado autofirmado para no bloquear el acceso desde navegadores durante las pruebas.

## Tabla de enrutamiento

| Ruta pública | Destino interno | Características |
| :--- | :--- | :--- |
| `GET /` | Respuesta directa de Nginx | JSON con estado del gateway, endpoints y políticas activas |
| `/api/chat` y `/api/ai` | Redirección `301` | Normaliza a `/api/chat/` y `/api/ai/` |
| `/api/chat/` | `http://chat_backend/` (`chat-service:8000/`) | HTTP/1.1 con `keepalive`, rate limit `10r/s` (`burst=20`) |
| `/api/chat/ws/` | `http://chat_backend/ws/` (`chat-service:8000/ws/`) | Proxy WebSocket (`Upgrade`, `Connection: upgrade`), timeouts `3600s`, rate limit `10r/s` |
| `/api/ai/` | `http://ai_backend/` (`ai-service:8000/`) | HTTP/1.1 con `keepalive`, rate limit `5r/s` (`burst=10`), timeouts `10s` connect / `60s` read-send |

Ver el fundamento de cada política en los documentos de conceptos: [Seguridad](02_SEGURIDAD.md), [Proxy reverso](04_PROXY.md) y [Comunicación](05_COMUNICACION.md).
