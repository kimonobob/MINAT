# Deja MINAT arrancando solo en la PC de un local, sin ventana negra.
#
#   Clic derecho > "Ejecutar con PowerShell"  (como administrador)
#   o:  powershell -ExecutionPolicy Bypass -File instalar_windows.ps1
#
# Registra una tarea programada que arranca MINAT al encender la
# computadora, sin que nadie inicie sesión y sin dejar una consola abierta.
#
# Por qué una tarea programada y no un servicio de Windows: un servicio de
# verdad necesita NSSM u otro envoltorio que hay que descargar e instalar
# aparte. La tarea programada viene con Windows, hace lo mismo para este
# caso y se quita con una línea. En el local de un cliente, cuantas menos
# piezas haya que instalar, menos hay que arreglar.
#
# Para quitarlo:
#   Unregister-ScheduledTask -TaskName "MINAT" -Confirm:$false

param(
    [string]$Carpeta = (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)),
    [string]$Tarea = "MINAT"
)

$ErrorActionPreference = "Stop"

Write-Host ""
Write-Host "  Instalando MINAT como tarea de arranque" -ForegroundColor Cyan
Write-Host "  Carpeta: $Carpeta"
Write-Host ""

# --- comprobaciones antes de tocar nada ---
$python = Join-Path $Carpeta ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "  No encuentro el entorno virtual en $python" -ForegroundColor Red
    Write-Host "  Créalo primero:  python -m venv .venv  y  .venv\Scripts\pip install -r requirements.txt"
    exit 1
}
if (-not (Test-Path (Join-Path $Carpeta ".env"))) {
    Write-Host "  Falta el archivo .env en $Carpeta" -ForegroundColor Red
    Write-Host "  Copia .env.example a .env y complétalo."
    exit 1
}

# --- que la instalación esté sana antes de dejarla corriendo sola ---
Write-Host "  Revisando la instalación..." -ForegroundColor Cyan
& $python -m scripts.revisar_produccion
if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "  La revisión encontró algo GRAVE. Arréglalo antes de instalar." -ForegroundColor Red
    Write-Host "  (Instalarlo así solo consigue que el problema aparezca sin nadie mirando.)"
    exit 1
}

# --- la tarea ---
$accion = New-ScheduledTaskAction -Execute $python -Argument "run.py" -WorkingDirectory $Carpeta

# Al arrancar la máquina, sin que nadie inicie sesión. Un local enciende la
# PC y abre; nadie debería tener que acordarse de arrancar la facturación.
$disparador = New-ScheduledTaskTrigger -AtStartup

$opciones = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero)

# SYSTEM: arranca sin sesión iniciada y sin ventana.
$identidad = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest

if (Get-ScheduledTask -TaskName $Tarea -ErrorAction SilentlyContinue) {
    Write-Host "  Ya existía una tarea '$Tarea': se reemplaza." -ForegroundColor Yellow
    Unregister-ScheduledTask -TaskName $Tarea -Confirm:$false
}

Register-ScheduledTask -TaskName $Tarea -Action $accion -Trigger $disparador `
    -Settings $opciones -Principal $identidad `
    -Description "Motor de facturacion electronica MINAT" | Out-Null

Start-ScheduledTask -TaskName $Tarea
Start-Sleep -Seconds 6

# --- comprobar que de verdad quedó sirviendo ---
try {
    $salud = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/health" -TimeoutSec 5
    Write-Host ""
    Write-Host "  Listo. MINAT responde: $($salud.status)" -ForegroundColor Green
    Write-Host "  Arrancará solo cada vez que se encienda esta computadora."
    Write-Host ""
    Write-Host "  Caja del local : http://127.0.0.1:8000/local/caja.html"
    Write-Host "  Consola        : http://127.0.0.1:8000/consola/"
    Write-Host ""
    Write-Host "  Para quitarlo  : Unregister-ScheduledTask -TaskName '$Tarea' -Confirm:`$false"
}
catch {
    Write-Host ""
    Write-Host "  La tarea quedó registrada pero MINAT no contesta todavía." -ForegroundColor Yellow
    Write-Host "  Mira qué pasó:  Get-ScheduledTask -TaskName '$Tarea' | Get-ScheduledTaskInfo"
    exit 1
}
