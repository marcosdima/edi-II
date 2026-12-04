#!/usr/bin/env bash
set -euo pipefail

# Setup script for Proxy Reverso con Nginx (Linux + Windows Git Bash / WSL)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

INSTALL_DEV=false
for arg in "$@"; do
    case "$arg" in
        --dev)
            INSTALL_DEV=true
            ;;
        -h|--help)
            cat <<'EOF'
Uso: ./scripts/setup.sh [--dev]

Opciones:
  --dev    Instala además dependencias de los microservicios y herramientas
           de verificación local (pytest, ruff, pyright).
  -h       Muestra esta ayuda.
EOF
            exit 0
            ;;
        *)
            echo "[ERROR] Opción desconocida: $arg (usá --help)" >&2
            exit 1
            ;;
    esac
done

# Detect operating system
UNAME_S="$(uname -s 2>/dev/null || echo Unknown)"
case "$UNAME_S" in
    Linux*)
        if grep -qiE "microsoft|wsl" /proc/version 2>/dev/null; then
            OS_KIND="windows_wsl"
            OS_LABEL="Windows (WSL)"
        else
            OS_KIND="linux"
            OS_LABEL="Linux"
        fi
        ;;
    MINGW*|MSYS*|CYGWIN*)
        OS_KIND="windows_bash"
        OS_LABEL="Windows (Git Bash / MSYS)"
        ;;
    Darwin*)
        OS_KIND="macos"
        OS_LABEL="macOS"
        ;;
    *)
        OS_KIND="unknown"
        OS_LABEL="$UNAME_S"
        ;;
esac

echo "========================================"
echo "  Instalación - Proxy Reverso con Nginx "
echo "  Sistema detectado: $OS_LABEL"
echo "========================================"
echo

# Locate Python 3.10+ (3.12+ recommended)
PYTHON_CMD=()
if [[ "$OS_KIND" == "windows_bash" ]]; then
    if command -v py >/dev/null 2>&1 && py -3 --version >/dev/null 2>&1; then
        PYTHON_CMD=(py -3)
    elif command -v python >/dev/null 2>&1 && python --version >/dev/null 2>&1; then
        PYTHON_CMD=(python)
    elif command -v python3 >/dev/null 2>&1 && python3 --version >/dev/null 2>&1; then
        PYTHON_CMD=(python3)
    fi
else
    if command -v python3 >/dev/null 2>&1; then
        PYTHON_CMD=(python3)
    elif command -v python >/dev/null 2>&1; then
        PYTHON_CMD=(python)
    fi
fi

if [[ ${#PYTHON_CMD[@]} -eq 0 ]]; then
    echo "[ERROR] No se encontró Python 3 en el PATH." >&2
    if [[ "$OS_KIND" == "linux" || "$OS_KIND" == "windows_wsl" ]]; then
        echo "  Instalalo con: sudo apt update && sudo apt install -y python3 python3-venv python3-pip" >&2
    else
        echo "  Instalalo desde https://www.python.org/downloads/ (marcá 'Add Python to PATH')." >&2
    fi
    exit 1
fi

PY_VERSION="$("${PYTHON_CMD[@]}" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")')"
PY_OK="$("${PYTHON_CMD[@]}" -c 'import sys; print("1" if sys.version_info >= (3, 10) else "0")')"
if [[ "$PY_OK" != "1" ]]; then
    echo "[ERROR] Se requiere Python 3.10+ (3.12+ recomendado). Detectado: $PY_VERSION" >&2
    exit 1
fi
echo "[OK] Python $PY_VERSION (${PYTHON_CMD[*]})"

# Create virtual environment
VENV_DIR="$PROJECT_ROOT/.venv"
if [[ ! -d "$VENV_DIR" ]]; then
    echo "[•] Creando entorno virtual en .venv..."
    if ! "${PYTHON_CMD[@]}" -m venv "$VENV_DIR"; then
        echo "[ERROR] Falló la creación de .venv." >&2
        if [[ "$OS_KIND" == "linux" || "$OS_KIND" == "windows_wsl" ]]; then
            echo "  En Debian/Ubuntu instalá: sudo apt install -y python3-venv" >&2
        fi
        exit 1
    fi
    echo "[OK] Entorno virtual .venv creado."
else
    echo "[OK] Entorno virtual .venv ya existe."
fi

# Resolve venv Python binary across Linux/Windows
if [[ -x "$VENV_DIR/Scripts/python.exe" ]]; then
    VENV_PY="$VENV_DIR/Scripts/python.exe"
    ACTIVATE_HINT="source .venv/Scripts/activate"
    RUN_HINT="python cli.py"
elif [[ -x "$VENV_DIR/bin/python" ]]; then
    VENV_PY="$VENV_DIR/bin/python"
    ACTIVATE_HINT="source .venv/bin/activate"
    RUN_HINT="python3 cli.py"
else
    echo "[ERROR] No se encontró el binario de Python dentro de $VENV_DIR." >&2
    exit 1
fi

echo "[•] Actualizando pip..."
"$VENV_PY" -m pip install --upgrade pip

echo "[•] Instalando dependencias desde requirements.txt..."
"$VENV_PY" -m pip install -r "$PROJECT_ROOT/requirements.txt"

if [[ "$INSTALL_DEV" == "true" ]]; then
    echo "[•] Instalando dependencias de servicios y verificación (--dev)..."
    if [[ -f "$PROJECT_ROOT/services/chat_service/requirements.txt" ]]; then
        "$VENV_PY" -m pip install -r "$PROJECT_ROOT/services/chat_service/requirements.txt"
    fi
    if [[ -f "$PROJECT_ROOT/services/ai_service/requirements.txt" ]]; then
        "$VENV_PY" -m pip install -r "$PROJECT_ROOT/services/ai_service/requirements.txt"
    fi
    "$VENV_PY" -m pip install pytest ruff pyright
fi

# Ensure .env exists
if [[ ! -f "$PROJECT_ROOT/.env" ]]; then
    if [[ -f "$PROJECT_ROOT/.env.example" ]]; then
        cp "$PROJECT_ROOT/.env.example" "$PROJECT_ROOT/.env"
        echo "[OK] Archivo .env creado a partir de .env.example."
    else
        echo "[WARN] No se encontró .env.example; omitiendo creación de .env."
    fi
else
    echo "[OK] Archivo .env ya existe (sin sobrescribir)."
fi

# Check optional tools (Docker & ngrok)
echo
echo "--- Verificación de herramientas opcionales ---"
if command -v docker >/dev/null 2>&1; then
    echo "[OK] Docker: $(docker --version)"
    if docker compose version >/dev/null 2>&1; then
        echo "[OK] Docker Compose: $(docker compose version --short 2>/dev/null || echo disponible)"
    else
        echo "[WARN] 'docker compose' no disponible. Necesario solo para modo Servidor."
    fi
else
    echo "[INFO] Docker no encontrado (requerido para modo Servidor; el modo Cliente funciona sin Docker)."
fi

if command -v ngrok >/dev/null 2>&1; then
    echo "[OK] ngrok: $(ngrok version 2>/dev/null || echo instalado)"
else
    echo "[INFO] ngrok no encontrado (opcional, solo para exponer el túnel público desde el Servidor)."
fi

echo
echo "========================================"
echo "  Instalación completada                "
echo "========================================"
echo "Para activar el entorno virtual:"
echo "  $ACTIVATE_HINT"
echo
echo "Para abrir la TUI:"
echo "  $RUN_HINT"
