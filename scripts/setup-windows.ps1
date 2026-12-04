<#
.SYNOPSIS
    Script de instalación para Proxy Reverso con Nginx en Windows (PowerShell).
.DESCRIPTION
    Crea el entorno virtual .venv, actualiza pip, instala requirements.txt,
    inicializa .env desde .env.example y verifica Docker / ngrok opcionales.
.PARAMETER Dev
    Instala también dependencias de los microservicios y pytest/ruff/pyright.
#>
[CmdletBinding()]
param(
    [switch]$Dev
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir

Write-Host "========================================"
Write-Host "  Instalacion - Proxy Reverso con Nginx "
Write-Host "  Sistema detectado: Windows (PowerShell)"
Write-Host "========================================"
Write-Host ""

# Locate Python 3.10+
$PythonExe = $null
$PythonPrefixArgs = @()

if (Get-Command py -ErrorAction SilentlyContinue) {
    try {
        & py -3 --version *> $null
        if ($LASTEXITCODE -eq 0) {
            $PythonExe = "py"
            $PythonPrefixArgs = @("-3")
        }
    } catch {}
}

if (-not $PythonExe -and (Get-Command python -ErrorAction SilentlyContinue)) {
    try {
        & python --version *> $null
        if ($LASTEXITCODE -eq 0) {
            $PythonExe = "python"
            $PythonPrefixArgs = @()
        }
    } catch {}
}

if (-not $PythonExe) {
    Write-Error "No se encontro Python 3 en el PATH. Instalalo desde https://www.python.org/downloads/ marcando 'Add Python to PATH'."
    exit 1
}

$PyVersion = & $PythonExe @PythonPrefixArgs -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"
$PyOk = & $PythonExe @PythonPrefixArgs -c "import sys; print('1' if sys.version_info >= (3, 10) else '0')"
if ($PyOk -ne "1") {
    Write-Error "Se requiere Python 3.10+ (3.12+ recomendado). Detectado: $PyVersion"
    exit 1
}
Write-Host "[OK] Python $PyVersion ($PythonExe $($PythonPrefixArgs -join ' '))"

# Create virtual environment
$VenvDir = Join-Path $ProjectRoot ".venv"
if (-not (Test-Path $VenvDir)) {
    Write-Host "[*] Creando entorno virtual en .venv..."
    & $PythonExe @PythonPrefixArgs -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Fallo la creacion del entorno virtual .venv."
        exit 1
    }
    Write-Host "[OK] Entorno virtual .venv creado."
} else {
    Write-Host "[OK] Entorno virtual .venv ya existe."
}

$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Error "No se encontro $VenvPython."
    exit 1
}

Write-Host "[*] Actualizando pip..."
& $VenvPython -m pip install --upgrade pip

Write-Host "[*] Instalando dependencias desde requirements.txt..."
& $VenvPython -m pip install -r (Join-Path $ProjectRoot "requirements.txt")

if ($Dev) {
    Write-Host "[*] Instalando dependencias de servicios y verificacion (-Dev)..."
    $ChatReq = Join-Path $ProjectRoot "services\chat_service\requirements.txt"
    $AiReq = Join-Path $ProjectRoot "services\ai_service\requirements.txt"
    if (Test-Path $ChatReq) {
        & $VenvPython -m pip install -r $ChatReq
    }
    if (Test-Path $AiReq) {
        & $VenvPython -m pip install -r $AiReq
    }
    & $VenvPython -m pip install pytest ruff pyright
}

# Ensure .env exists
$EnvFile = Join-Path $ProjectRoot ".env"
$EnvExample = Join-Path $ProjectRoot ".env.example"
if (-not (Test-Path $EnvFile)) {
    if (Test-Path $EnvExample) {
        Copy-Item $EnvExample $EnvFile
        Write-Host "[OK] Archivo .env creado a partir de .env.example."
    } else {
        Write-Warning "No se encontro .env.example; omitiendo creacion de .env."
    }
} else {
    Write-Host "[OK] Archivo .env ya existe (sin sobrescribir)."
}

# Check optional tools (Docker & ngrok)
Write-Host ""
Write-Host "--- Verificacion de herramientas opcionales ---"
if (Get-Command docker -ErrorAction SilentlyContinue) {
    $DockerVer = & docker --version
    Write-Host "[OK] Docker: $DockerVer"
    try {
        & docker compose version *> $null
        if ($LASTEXITCODE -eq 0) {
            Write-Host "[OK] Docker Compose disponible."
        } else {
            Write-Warning "'docker compose' no disponible. Necesario solo para modo Servidor."
        }
    } catch {
        Write-Warning "'docker compose' no disponible."
    }
} else {
    Write-Host "[INFO] Docker no encontrado (requerido para modo Servidor; el modo Cliente funciona sin Docker)."
}

if (Get-Command ngrok -ErrorAction SilentlyContinue) {
    Write-Host "[OK] ngrok instalado."
} else {
    Write-Host "[INFO] ngrok no encontrado (opcional, solo para tunel publico desde el Servidor)."
}

Write-Host ""
Write-Host "========================================"
Write-Host "  Instalacion completada                "
Write-Host "========================================"
Write-Host "Para activar el entorno virtual (PowerShell):"
Write-Host "  .\.venv\Scripts\Activate.ps1"
Write-Host "O en CMD:"
Write-Host "  .venv\Scripts\activate.bat"
Write-Host ""
Write-Host "Para abrir la TUI:"
Write-Host "  python cli.py"
