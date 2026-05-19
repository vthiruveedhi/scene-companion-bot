@echo off
setlocal

set "PORT=8002"

echo Stopping chat server processes on or related to port %PORT%...

for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":%PORT% " ^| findstr LISTENING') do (
    echo Stopping process %%P using port %PORT%...
    taskkill /PID %%P /F >nul 2>&1
)

powershell -NoProfile -Command "$self=$PID; Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $self -and $_.CommandLine -match 'custom_chat_app.server:app|custom_chat_app.run_chat_server|server:app.*8002' } | ForEach-Object { Write-Host ('Stopping stale chat process ' + $_.ProcessId); Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

echo Done.
