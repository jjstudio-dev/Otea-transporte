<#
.SYNOPSIS
  Instala Otea en Windows sin binarios de terceros.

.DESCRIPTION
  1. Busca Python 3.12 o superior (lanzador `py` o `python`).
  2. Crea un entorno en %LOCALAPPDATA%\DashTiempo\venv e instala el paquete (wheel, carpeta del proyecto o PyPI).
  3. Ejecuta `dash-tiempo init`: carpetas data, secrets, config y plugins FUERA de carpetas sincronizadas.
  4. Registra una tarea programada "DashTiempo" que arranca `dash-tiempo serve` al iniciar sesión, sin ventana.
     Los logs van a %LOCALAPPDATA%\DashTiempo\logs\dash.log (con rotación).

.PARAMETER Source
  Qué instalar: ruta a una .whl, a la carpeta del proyecto, o vacío para usar la carpeta de este script.

.PARAMETER NoTask
  No registra la tarea programada (arranque manual con `dash-tiempo serve`).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File infrastructure\windows\install.ps1
  powershell -ExecutionPolicy Bypass -File install.ps1 -Source .\otea-1.0.0-py3-none-any.whl
#>
[CmdletBinding()]
param(
  [string]$Source = "",
  [switch]$NoTask,
  [int]$Port = 8000
)
$ErrorActionPreference = "Stop"

$Root = Join-Path $env:LOCALAPPDATA "DashTiempo"
$Venv = Join-Path $Root "venv"
$Logs = Join-Path $Root "logs"
$Config = Join-Path $Root "config"
$TaskName = "DashTiempo"

function Find-Python {
  foreach ($candidate in @(@("py", "-3.12"), @("py", "-3"), @("python"))) {
    $exe = $candidate[0]
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
    $extra = @()
    if ($candidate.Count -gt 1) { $extra = @($candidate[1..($candidate.Count - 1)]) }
    $version = & $exe @extra -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($LASTEXITCODE -eq 0 -and $version -and [version]$version -ge [version]"3.12") { return @($exe) + $extra }
  }
  throw "Hace falta Python 3.12 o superior (https://www.python.org/downloads/ o winget install Python.Python.3.12)"
}

if (-not $Source) { $Source = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path }
Write-Host "Instalando Otea desde: $Source"

$py = Find-Python
New-Item -ItemType Directory -Force -Path $Root, $Logs, $Config | Out-Null
if (-not (Test-Path (Join-Path $Venv "Scripts\python.exe"))) {
  Write-Host "Creando entorno en $Venv"
  $pyArgs = @()
  if ($py.Count -gt 1) { $pyArgs = $py[1..($py.Count - 1)] }
  & $py[0] @pyArgs -m venv $Venv
  if ($LASTEXITCODE -ne 0) { throw "No se pudo crear el entorno virtual" }
}
$VenvPy = Join-Path $Venv "Scripts\python.exe"
& $VenvPy -m pip install --upgrade pip --quiet
& $VenvPy -m pip install --upgrade $Source
if ($LASTEXITCODE -ne 0) { throw "pip install falló" }

# Configuración mínima del servicio: logs a fichero (la tarea no tiene consola) y puerto
$envFile = Join-Path $Config ".env"
if (-not (Test-Path $envFile)) {
  @(
    "# Configuración de Otea (variables DT_*). Ver .env.example del proyecto.",
    "DT_PORT=$Port",
    "DT_LOG_FILE=$(Join-Path $Logs 'dash.log')",
    "# DT_BIND=100.x.y.z   # IP de Tailscale para tus apps (obliga a autenticarse)"
  ) | Set-Content -Path $envFile -Encoding utf8
}

$Cli = Join-Path $Venv "Scripts\dash-tiempo.exe"
Push-Location $Root
try { & $Cli init } finally { Pop-Location }

if (-not $NoTask) {
  $pythonw = Join-Path $Venv "Scripts\pythonw.exe"
  $action = New-ScheduledTaskAction -Execute $pythonw -Argument "-m dash_api.cli serve" -WorkingDirectory $Root
  $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
  $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Days 0)
  Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "Otea (dash-tiempo serve)" -Force | Out-Null
  Start-ScheduledTask -TaskName $TaskName
  Write-Host "Tarea programada '$TaskName' registrada y arrancada."
}

Write-Host ""
Write-Host "Listo. Abre http://127.0.0.1:$Port"
Write-Host "Comprobar la instalación:      & '$Cli' doctor"
Write-Host "Contraseña para la web (LAN/VPN): & '$Cli' user set-password"
Write-Host "Keys para tus apps:            & '$Cli' apikey create movil -s read:weather -s read:history"
