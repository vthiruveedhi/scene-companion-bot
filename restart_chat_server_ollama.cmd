@echo off
setlocal

set "PORT=8002"
set "ROOT=C:\Users\admin\Documents\ComfyUI"
set "PYTHON=C:\Users\admin\AppData\Local\Programs\ComfyUI\resources\ComfyUI\.venv\Scripts\python.exe"
set "LLM_BACKEND=ollama"
set "TTS_TURBO_WARMUP_ENABLED=1"

if exist "%ROOT%\stop_chat_server.cmd" call "%ROOT%\stop_chat_server.cmd"

echo Checking port %PORT%...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":%PORT% " ^| findstr LISTENING') do (
    echo Stopping process %%P using port %PORT%...
    taskkill /PID %%P /F >nul 2>&1
)
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'custom_chat_app.server:app|custom_chat_app.run_chat_server|server:app.*8002' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

cd /d "%ROOT%"
echo Python runtime: %PYTHON%
echo Starting chat server on 0.0.0.0:%PORT% using Ollama...
echo Phone URL: http://192.168.68.54:%PORT%
echo.
set "CHAT_SERVER_HOST=0.0.0.0"
set "CHAT_SERVER_PORT=%PORT%"
set "CHAT_SSL_CERTFILE="
set "CHAT_SSL_KEYFILE="
"%PYTHON%" -m custom_chat_app.run_chat_server
