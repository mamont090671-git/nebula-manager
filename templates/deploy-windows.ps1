# nebula-deploy — исполняется ЛОКАЛЬНО на узле Windows.
# Генерируется nebula-manager для узла {{NODE_NAME}}. Не редактировать вручную.
#
# Режим запуска:
#   manual — пользователь распаковал архив и выполняет из PowerShell:
#            .\deploy-windows.ps1 (или Unblock-File .\deploy-windows.ps1; .\deploy-windows.ps1)

param(
    [string]$NodeName = "{{NODE_NAME}}",
    [string]$NebulaDir = "C:\nebula\{{NETWORK_NAME}}",
    [string]$NebulaVersion = "{{NEBULA_VERSION}}",
    [bool]$InlineCerts = {{INLINE_CERTS}}
)

$ErrorActionPreference = "Stop"
$TMP = Join-Path $env:TEMP "nebula-deploy-$NodeName"

function Log {
    param([string]$Message)
    $timestamp = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    Write-Host "$timestamp $Message"
    Add-Content -Path "C:\Windows\Temp\nebula-deploy.log" -Value "$timestamp $Message" -ErrorAction SilentlyContinue
}

function Fail {
    param([string]$Message)
    Log "FAIL node=$NodeName: $Message"
    exit 1
}

# 1. Проверка прав администратора
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
$isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Fail "запустите от администратора: PowerShell -Verb RunAs"
}

# 2. Определение архитектуры
$ARCH = if ([Environment]::Is64BitOperatingSystem) { "amd64" } else { "386" }
$NA = "windows-$ARCH"

# 3. Определение источника (архив рядом со скриптом)
$SCRIPT_DIR = Split-Path -Parent $MyInvocation.MyCommand.Path
$ARCHIVE = Join-Path $SCRIPT_DIR "$NodeName.tar.gz"

if (-not (Test-Path $ARCHIVE)) {
    Fail "архив не найден: $ARCHIVE"
}

# Распаковка архива
New-Item -ItemType Directory -Force -Path $TMP | Out-Null
tar xzf $ARCHIVE -C $TMP

# 4. Проверка источника
$required_files = @("config.yaml")
if (-not $InlineCerts) {
    $required_files += @("ca.crt", "$NodeName.crt", "$NodeName.key")
}

foreach ($f in $required_files) {
    if (-not (Test-Path (Join-Path $TMP $f))) {
        Fail "source file missing: $f (в $TMP)"
    }
}

# 5. Бинарники: скачивать только если на узле НЕТ версии $NebulaVersion
$NEBULA_EXE = Join-Path $NebulaDir "nebula.exe"
$NEBULA_CERT_EXE = Join-Path $NebulaDir "nebula-cert.exe"

SKIP_DL = $false
if ((Test-Path $NEBULA_EXE) -and (Test-Path $NEBULA_CERT_EXE)) {
    $LOCAL_VER = & $NEBULA_EXE -version 2>$null | Select-String "Version:" | ForEach-Object { ($_ -split " ")[-1] }
    if ($LOCAL_VER -eq $NebulaVersion) {
        $SKIP_DL = $true
        Log "nebula $NebulaVersion already installed — skip download"
    }
}

if (-not $SKIP_DL) {
    $URL = "https://github.com/slackhq/nebula/releases/download/v$NebulaVersion/nebula-$NA.tar.gz"
    $ARCHIVE_PATH = Join-Path $TMP "nebula.tar.gz"
    
    Log "скачивание: $URL"
    try {
        Invoke-WebRequest -Uri $URL -OutFile $ARCHIVE_PATH -UseBasicParsing -TimeoutSec 60
    } catch {
        Fail "download failed: $_"
    }
    
    tar xzf $ARCHIVE_PATH -C $TMP
}

# 6. Остановить и удалить старый сервис
$SERVICE_NAME = "nebula-$NodeName"
$existing_service = Get-Service -Name $SERVICE_NAME -ErrorAction SilentlyContinue
if ($existing_service) {
    Log "остановка сервиса $SERVICE_NAME"
    Stop-Service -Name $SERVICE_NAME -Force -ErrorAction SilentlyContinue
    sc.exe delete $SERVICE_NAME | Out-Null
}

# 7. Установка файлов
New-Item -ItemType Directory -Force -Path $NebulaDir | Out-Null

if (-not $SKIP_DL) {
    # Чистое удаление старых бинарников
    Remove-Item -Path (Join-Path $NebulaDir "*.exe") -Force -ErrorAction SilentlyContinue
    
    Copy-Item -Path (Join-Path $TMP "nebula.exe") -Destination $NEBULA_EXE -Force
    Copy-Item -Path (Join-Path $TMP "nebula-cert.exe") -Destination $NEBULA_CERT_EXE -Force
}

# Копирование конфигов и сертификатов
Copy-Item -Path (Join-Path $TMP "config.yaml") -Destination (Join-Path $NebulaDir "config.yaml") -Force

if (-not $InlineCerts) {
    Copy-Item -Path (Join-Path $TMP "ca.crt") -Destination (Join-Path $NebulaDir "ca.crt") -Force
    Copy-Item -Path (Join-Path $TMP "$NodeName.crt") -Destination (Join-Path $NebulaDir "$NodeName.crt") -Force
    Copy-Item -Path (Join-Path $TMP "$NodeName.key") -Destination (Join-Path $NebulaDir "$NodeName.key") -Force
}

# 8. Создание Windows-сервиса
Log "создание сервиса $SERVICE_NAME"
$BIN_PATH = "$NEBULA_EXE -config `"$NebulaDir\config.yaml`""

sc.exe create $SERVICE_NAME binPath= $BIN_PATH start= auto | Out-Null
if ($LASTEXITCODE -ne 0) {
    Fail "sc.exe create failed with code $LASTEXITCODE"
}

sc.exe description $SERVICE_NAME "Nebula overlay networking ($NodeName)" | Out-Null

# 9. Запуск сервиса
Log "запуск сервиса $SERVICE_NAME"
Start-Service -Name $SERVICE_NAME
if ($LASTEXITCODE -ne 0) {
    Fail "Start-Service failed"
}

# 10. Очистка временных файлов
Remove-Item -Path $TMP -Recurse -Force -ErrorAction SilentlyContinue

# 11. Итог
Log "OK node=$NodeName version=v$NebulaVersion dir=$NebulaDir service=$SERVICE_NAME"
"OK $(Get-Date -Format 'yyyy-MM-ddTHH:mm:ssZ') node=$NodeName" | Out-File -FilePath "C:\Windows\Temp\nebula-deploy-status" -Append