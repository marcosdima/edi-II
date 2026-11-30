# Resumen para defender el proyecto

## En una frase
Un **reverse proxy Nginx** es la única puerta de entrada (HTTPS) a dos microservicios Flask (`chat-service` y `ai-service`) que viven aislados en una red interna de Docker.

## Cómo fluye una petición
```text
Cliente --HTTP :80--> Nginx --301--> HTTPS
Cliente --HTTPS/WSS :443--> Nginx --HTTP/WS plano :8000--> chat-service | ai-service
chat-service --HTTP interno--> ai-service   (cuando alguien escribe /ai en una sala)
ai-service --HTTPS--> Groq/OpenRouter       (o respuesta fallback offline)
```

## Qué hace Nginx (en orden)
| # | Qué | Para qué | Resultado |
| :-- | :--- | :--- | :--- |
| 1 | Redirige 80 → 443 | Forzar HTTPS | `301` |
| 2 | Termina TLS (1.2/1.3, cert autofirmado) | Cifrar cliente ↔ proxy | — |
| 3 | Control de acceso (`X-Country-Code`, IPs en lista negra, `X-Simulate-Blocked-IP`) | Bloquear orígenes no deseados | `403` |
| 4 | Límite de tamaño (5 MB) | Evitar payloads enormes | `413` |
| 5 | Rate limit por IP (chat 10 r/s, ai 5 r/s) | Evitar abuso / proteger cuota del LLM | `429` |
| 6 | Enruta por prefijo (`/api/chat/`, `/api/chat/ws/`, `/api/ai/`) y agrega `X-Forwarded-*` | Un solo punto de entrada | — |
| 7 | Si el backend está caído / lento | Aislar fallas | `502` / `504` |
| 8 | Log de auditoría | Trazabilidad | `access.log` |

Todos los errores salen en **JSON** (no HTML).

## Conceptos clave (preguntas típicas)
- **TLS termination:** el proxy descifra; el tramo interno es HTTP plano. Es aceptable porque la red `app-network` es privada, pero *no* está cifrada.
- **Aislamiento:** solo `reverse-proxy` publica puertos. Los servicios no tienen `ports:`, así que nadie los alcanza sin pasar por Nginx.
- **Certificado autofirmado:** cifra pero no autentica; por eso el cliente usa `verify=False`. En producción: CA (Let's Encrypt).
- **WebSocket:** arranca como HTTP con `Upgrade`, responde `101`, y sigue por la misma conexión TCP. WSS = lo mismo dentro de TLS. Timeouts de 3600 s para no cortar salas.
- **Rate limit ≠ load balancing:** el primero limita pedidos; el segundo reparte entre réplicas. Aquí solo hay rate limit (hay `upstream` pero una sola instancia).
- **Autenticación:** HTTPS protege el transporte, no identifica usuarios. Aquí el login es simplificado (solo `username`, sin contraseña ni token).
- **CORS:** no está configurado, porque los clientes son CLI/TUI y no navegadores.
- **Health checks:** `GET /health` en ambos servicios; el proxy arranca solo cuando están `healthy`.
- **Aislamiento de fallas:** `python3 cli.py stop ai-service` → solo `/api/ai/` devuelve `502`; el chat sigue andando.
- **Fallback del AI:** sin API key, modo offline o error del proveedor → respuesta determinística (`is_fallback: true`).

## Dónde mirar el detalle
| Tema | Archivo |
| :--- | :--- |
| Componentes y stack | [01_ARQUITECTURA.md](01_ARQUITECTURA.md) |
| TLS, certificados, MITM | [02_SEGURIDAD.md](02_SEGURIDAD.md) |
| Docker, puertos, DNS | [03_REDES.md](03_REDES.md) |
| Proxy, rate limit, 4xx/5xx | [04_PROXY.md](04_PROXY.md) |
| WebSockets, timeouts, health | [05_COMUNICACION.md](05_COMUNICACION.md) |
| Config de Nginx | [06_IMPLEMENTACION_NGINX.md](06_IMPLEMENTACION_NGINX.md) |
| Endpoints de los servicios | [07_MICROSERVICIOS_API.md](07_MICROSERVICIOS_API.md) |
| Estructura del proyecto | [08_ESTRUCTURA.md](08_ESTRUCTURA.md) |
| Referencias (RFCs) | [09_REFERENCIAS.md](09_REFERENCIAS.md) |
