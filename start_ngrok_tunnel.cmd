@echo off
setlocal EnableExtensions

set "ROOT=C:\Users\admin\Documents\ComfyUI"
set "APP_ROOT=%ROOT%\custom_chat_app"
set "PINNED_BIN=%APP_ROOT%\bin\ngrok-current\ngrok.exe"
set "SECRET_DIR=%APP_ROOT%\secrets"
set "CONFIG_DIR=%APP_ROOT%\config"
set "SECRET_FILE=%SECRET_DIR%\ngrok_authtoken.txt"
set "CONFIG_FILE=%CONFIG_DIR%\ngrok.yml"
set "LOG_FILE=%APP_ROOT%\logs\ngrok-tunnel.log"
set "PORT=8002"
set "BIN="

if not exist "%SECRET_DIR%" mkdir "%SECRET_DIR%" >nul 2>&1
if not exist "%CONFIG_DIR%" mkdir "%CONFIG_DIR%" >nul 2>&1

if exist "%PINNED_BIN%" (
    set "BIN=%PINNED_BIN%"
) else (
    for /f "usebackq delims=" %%I in (`powershell -NoProfile -Command "$paths = @(); $cmd = Get-Command ngrok -ErrorAction SilentlyContinue; if ($cmd) { $paths += $cmd.Source }; $paths += Get-ChildItem \"$env:LOCALAPPDATA\\Microsoft\\WinGet\\Packages\\Ngrok.Ngrok_*\\ngrok.exe\" -ErrorAction SilentlyContinue | Select-Object -ExpandProperty FullName; $paths | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1"`) do set "BIN=%%I"
)

if not defined BIN (
    echo ngrok.exe was not found.
    echo Install it first or update this script.
    exit /b 1
)

if not exist "%SECRET_FILE%" (
    echo No ngrok authtoken file found at:
    echo   %SECRET_FILE%
    echo.
    echo Paste your free ngrok authtoken into that file, save it, and run this script again.
    exit /b 1
)

set /p NGROK_TOKEN=<"%SECRET_FILE%"
if not defined NGROK_TOKEN (
    echo The ngrok authtoken file is empty:
    echo   %SECRET_FILE%
    exit /b 1
)

if /i "%NGROK_TOKEN%"=="PASTE_YOUR_NGROK_AUTHTOKEN_HERE" (
    echo Edit this file and replace the placeholder with your real ngrok authtoken:
    echo   %SECRET_FILE%
    exit /b 1
)

echo Stopping any existing ngrok tunnel...
powershell -NoProfile -Command ^
  "$targets = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'ngrok.exe' }; " ^
  "foreach ($proc in $targets) { taskkill /PID $proc.ProcessId /F | Out-Null }"

if exist "%LOG_FILE%" del /q "%LOG_FILE%" >nul 2>&1

echo Saving ngrok authtoken into local project config...
"%BIN%" config add-authtoken "%NGROK_TOKEN%" --config "%CONFIG_FILE%" >nul
if errorlevel 1 (
    echo Failed to save ngrok authtoken into:
    echo   %CONFIG_FILE%
    exit /b 1
)

echo Starting ngrok tunnel for https://127.0.0.1:%PORT% ...
start "ngrok Tunnel" /min cmd /c ""%BIN%" http https://127.0.0.1:%PORT% --host-header=rewrite --config "%CONFIG_FILE%" --log "%LOG_FILE%" --log-format json --log-level info"

echo Waiting for public URL...
powershell -NoProfile -Command ^
  "$api = 'http://127.0.0.1:4040/api/tunnels';" ^
  "$url = $null;" ^
  "for ($i = 0; $i -lt 30 -and -not $url; $i++) {" ^
  "  Start-Sleep -Seconds 1;" ^
  "  try {" ^
  "    $resp = Invoke-RestMethod -Uri $api -TimeoutSec 5;" ^
  "    $url = $resp.tunnels | Where-Object { $_.public_url -like 'https://*' } | Select-Object -ExpandProperty public_url -First 1;" ^
  "  } catch {}" ^
  "}" ^
  "if ($url) { Write-Host ''; Write-Host 'Public URL:' $url; Write-Host 'Log file:' '%LOG_FILE%' } else { Write-Host ''; Write-Host 'ngrok started, but the public URL was not available yet.'; Write-Host 'Check log:' '%LOG_FILE%'; exit 1 }"

endlocal
