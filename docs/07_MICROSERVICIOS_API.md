# Microservicios y API

## `chat-service` (prefijo público `/api/chat/`)

Microservicio *stateful* en Flask con persistencia en SQLite (modo `WAL`, `busy_timeout=5000` y `foreign_keys=ON`) y difusión en tiempo real mediante `flask-sock`.

| Método y ruta interna | Ruta pública vía Nginx | Función |
| :--- | :--- | :--- |
| `GET /health` | `GET /api/chat/health` | Estado de salud del servicio |
| `POST /auth/register` | `POST /api/chat/auth/register` | Registra u obtiene un usuario (`username`, opcional `display_name`) |
| `GET /users` / `GET /users/<username>` | `GET /api/chat/users` | Lista usuarios registrados o consulta un perfil |
| `POST /conversations` | `POST /api/chat/conversations` | Crea una sala entre usuarios registrados |
| `GET /users/<username>/conversations` | `GET /api/chat/users/<username>/conversations` | Lista salas del usuario con sus últimos 3 mensajes |
| `POST /conversations/<id>/participants` | `POST /api/chat/conversations/<id>/participants` | Agrega un usuario registrado a una sala |
| `GET /conversations/<id>/messages?limit=50` | `GET /api/chat/conversations/<id>/messages` | Historial de mensajes (`1..100`) |
| `POST /conversations/<id>/messages` | `POST /api/chat/conversations/<id>/messages` | Envía un mensaje (con broadcast WS) o ejecuta una directiva |
| `WS /ws/conversations/<id>` | `WSS /api/chat/ws/conversations/<id>` | Suscripción en tiempo real a eventos de la sala |

**Directivas disponibles en el chat:** `/title <nombre>`, `/members`, `/invite <usuario>`, `/ai <pregunta>` (alias `@ai`, `/ask`, `/@ai`), `/leave`, `/clear` y `/help`.

## `ai-service` (prefijo público `/api/ai/`)

Microservicio *stateless* en Flask que encapsula llamadas HTTPS hacia **Groq** (`llama-3.3-70b-versatile` por defecto) u **OpenRouter** (`meta-llama/llama-3-8b-instruct:free` por defecto).

| Método y ruta interna | Ruta pública vía Nginx | Función |
| :--- | :--- | :--- |
| `GET /health` | `GET /api/ai/health` | Estado del servicio, proveedor activo y disponibilidad de API key |
| `GET /info` | `GET /api/ai/info` | Configuración activa y metadatos recibidos del proxy |
| `POST /generate` | `POST /api/ai/generate` | Genera texto a partir de `prompt` (opcionales: `system_prompt`, `model`, `temperature`) |

Si `AI_API_KEY` no está definida, `AI_OFFLINE_MODE=true` o falla la API externa, responde con un mensaje determinístico (`is_fallback: true`) para garantizar continuidad en demostraciones offline.
