# Estructura del proyecto

```text
.
├── nginx/
│   ├── Dockerfile              # Imagen nginx:1.27-alpine + OpenSSL + generación de certificados
│   ├── generate_certs.sh       # Script de generación de certificado X.509 autofirmado
│   ├── nginx.conf              # Configuración global, hardening y formato audit_log
│   └── conf.d/
│       ├── proxy.conf          # Upstreams, TLS, rate limiting, control de acceso y rutas
│       └── proxy_headers.inc   # Cabeceras reenviadas hacia los backends
├── services/
│   ├── chat_service/           # Microservicio de chat (Flask, SQLAlchemy, Flask-Sock, SQLite)
│   └── ai_service/             # Microservicio de completado LLM con fallback offline
├── cli/                        # Cliente HTTP/WSS, control Docker, suite E2E y TUI (Textual)
├── tests/                      # Tests unitarios y de componentes (pytest)
├── docs/                       # Documentación técnica
├── docker-compose.yml          # Orquestación de servicios, red app-network y volumen chat_data
├── cli.py                      # Punto de entrada de la CLI / TUI
├── check.sh                    # Pipeline de calidad (ruff format, ruff lint, pyright, pytest)
├── Makefile                    # Atajos: check, format, lint, typecheck, test
├── requirements.txt            # Dependencias locales de la CLI/TUI
└── .env.example                # Plantilla de variables de entorno
```
