<#
.SYNOPSIS
  Desinstala Otea de Windows. Conserva tus datos salvo que pases -RemoveData.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File infrastructure\windows\uninstall.ps1
  powershell -ExecutionPolicy Bypass -File uninstall.ps1 -RemoveData
#>
[CmdletBinding()]
param([switch]$RemoveData)
$ErrorActionPreference = "Stop"

$Root = Join-Path $env:LOCALAPPDATA "DashTiempo"
$Venv = Join-Path $Root "venv"
$TaskName = "DashTiempo"

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
  Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
  Write-Host "Tarea programada '$TaskName' eliminada."
}

# Procesos del entorno de Otea que sigan vivos
Get-Process python, pythonw -ErrorAction SilentlyContinue |
  Where-Object { $_.Path -and $_.Path.StartsWith($Venv, [System.StringComparison]::OrdinalIgnoreCase) } |
  Stop-Process -Force -Confirm:$false

if (Test-Path $Venv) { Remove-Item -Recurse -Force $Venv; Write-Host "Entorno eliminado: $Venv" }

if ($RemoveData) {
  Remove-Item -Recurse -Force $Root -Confirm:$false
  Write-Host "Datos, keys y configuración eliminados: $Root"
} else {
  Write-Host "Se conservan datos, keys y configuración en $Root (usa -RemoveData para borrarlos)."
}
