# Redes e infraestructura

## DNS y resolución de nombres
- **Definición:** **DNS** (*Domain Name System*) traduce nombres legibles (como `chat-service` o `localhost`) en direcciones IP.
- **¿Para qué sirve?:** desacopla la configuración de direcciones IP efímeras que cambian al recrear contenedores.
- **Aplicación en el proyecto:** Docker incluye un servidor DNS embebido (`127.0.0.11`) para redes bridge definidas por el usuario. Nginx resuelve `chat-service` y `ai-service` por nombre de servicio, sin conocer sus IPs.

## Direcciones IP, puertos y TCP
- **Definición:** una **dirección IP** identifica un host o interfaz; un **puerto** (0–65535) identifica un servicio dentro de ese host. **TCP** es el protocolo de transporte orientado a conexión que garantiza entrega ordenada, confiable y control de flujo.
- **Relación con HTTP y WebSockets:** tanto **HTTP/1.1** como **WebSockets** operan sobre conexiones TCP. En HTTPS y WSS, TLS se ubica entre TCP y el protocolo de aplicación.
- **Aplicación en el proyecto:** `reverse-proxy` escucha en TCP `80` y `443`; `chat-service` y `ai-service` en TCP `8000`. En `nginx/nginx.conf` se habilitan `tcp_nopush on`, `tcp_nodelay on` y `keepalive_timeout 65`, y en `proxy.conf` `keepalive 32` en los upstreams para reutilizar conexiones TCP internas hacia Flask.

## Docker Networks, aislamiento de contenedores y Port Mapping
- **Definición:**
  - **Docker Network (bridge definida por usuario):** red virtual que interconecta contenedores y les provee DNS interno.
  - **Aislamiento:** al omitir `ports` en un contenedor, sus puertos no se publican en el host y quedan inaccesibles desde fuera de la red Docker.
  - **Port Mapping:** mapeo `puerto_host:puerto_contenedor` que expone un servicio interno al host.
- **Precisión técnica:** una red privada de Docker aísla el dominio de red frente al exterior, pero **no cifra automáticamente el tráfico entre contenedores**. La comunicación entre `reverse-proxy`, `chat-service` y `ai-service` viaja en HTTP/WS plano dentro de `app-network`; en entornos *zero trust* se añadiría cifrado interno (TLS/mTLS).
- **Aplicación en el proyecto:** solo `reverse-proxy` define `ports` (`${PROXY_HTTP_PORT:-80}:80` y `${PROXY_HTTPS_PORT:-443}:443`). Ni `chat-service` ni `ai-service` publican puertos.

```mermaid
flowchart TB
    EXT["Host / Red externa"]
    EXT -->|"Port Mapping :80 y :443"| RP["reverse-proxy (Nginx)<br/>Puertos publicados: 80, 443"]
    EXT -. "Acceso directo bloqueado (sin port mapping)" .-> CHAT
    EXT -. "Acceso directo bloqueado (sin port mapping)" .-> AI

    subgraph NET["Docker Bridge Network: app-network (DNS embebido)"]
        RP -->|"http://chat-service:8000 (HTTP/WS)"| CHAT["chat-service<br/>Puerto interno: 8000"]
        RP -->|"http://ai-service:8000 (HTTP)"| AI["ai-service<br/>Puerto interno: 8000"]
        CHAT -->|"http://ai-service:8000/generate"| AI
    end
```

## Service Discovery y comunicación interna entre microservicios
- **Definición:** mecanismo por el cual un servicio localiza la dirección de otro sin acoplarse a IPs fijas.
- **Aplicación en el proyecto:** gracias al DNS interno de `app-network` hay dos flujos por nombre de servicio:
  1. `reverse-proxy` → `chat-service:8000` y `ai-service:8000` (bloques `upstream` de `nginx/conf.d/proxy.conf`).
  2. `chat-service` → `ai-service:8000/generate` (en `services/chat_service/chat/services.py`, mediante `AI_SERVICE_URL`, por defecto `http://ai-service:8000/generate`), para que la directiva `/ai` consulte a la IA dentro de la red interna.
