@echo off
setlocal

set "PORT=18080"
set "BIN=C:\Users\admin\AppData\Local\Programs\ComfyUI\resources\ComfyUI\llamacpp_test\bin\b8683\llama-server.exe"
set "MODEL=C:\Users\admin\Documents\ollama-models\local-chat-model.gguf"
set "LOGDIR=C:\Users\admin\AppData\Local\Programs\ComfyUI\resources\ComfyUI\llamacpp_test\logs"

if not exist "%LOGDIR%" mkdir "%LOGDIR%"

echo Checking port %PORT%...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":%PORT% " ^| findstr LISTENING') do (
    echo Stopping process %%P using port %PORT%...
    taskkill /PID %%P /F >nul 2>&1
)

echo Starting llama.cpp on 127.0.0.1:%PORT%...
echo.
"%BIN%" -m "%MODEL%" -ngl 99 -t 12 -c 8192 --flash-attn on -b 512 --reasoning auto --reasoning-budget 64 --reasoning-format none --port %PORT% --host 127.0.0.1 --no-webui --log-file "%LOGDIR%\llama-server-%PORT%.native.log"

