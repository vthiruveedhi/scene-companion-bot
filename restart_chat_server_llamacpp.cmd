@echo off
setlocal

set "PORT=8003"
set "ROOT=C:\Users\admin\Documents\ComfyUI"
set "PYTHON=C:\Users\admin\AppData\Local\Programs\ComfyUI\resources\ComfyUI\.venv\Scripts\python.exe"
set "LLM_BACKEND=llamacpp"
set "LLAMA_CPP_BASE_URL=http://127.0.0.1:18080/v1"
set "LLAMA_CPP_MODEL=local-chat-model"
set "LLAMA_CPP_MODELFILE=C:\Users\admin\Documents\ollama-models\modelfile"
set "OLLAMA_WARMUP_ENABLED=0"
set "TTS_TURBO_WARMUP_ENABLED=1"

if exist "%ROOT%\stop_chat_server.cmd" call "%ROOT%\stop_chat_server.cmd"

echo Checking port %PORT%...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":%PORT% " ^| findstr LISTENING') do (
    echo Stopping process %%P using port %PORT%...
    taskkill /PID %%P /F >nul 2>&1
)
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'custom_chat_app.server:app|custom_chat_app.run_chat_server|server:app.*8003' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

cd /d "%ROOT%"
echo Python runtime: %PYTHON%
echo Starting llama.cpp chat server on 0.0.0.0:%PORT%...
echo Backend URL: %LLAMA_CPP_BASE_URL%
echo Phone URL: http://192.168.68.54:%PORT%
echo.
set "CHAT_SERVER_HOST=0.0.0.0"
set "CHAT_SERVER_PORT=%PORT%"
set "CHAT_SSL_CERTFILE="
set "CHAT_SSL_KEYFILE="
"%PYTHON%" -m custom_chat_app.run_chat_server

