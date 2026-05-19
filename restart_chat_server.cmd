@echo off
setlocal

set "PORT=8002"
set "LLAMA_PORT=18080"
set "ROOT=C:\Users\admin\Documents\ComfyUI"
set "PYTHON=C:\Users\admin\AppData\Local\Programs\ComfyUI\resources\ComfyUI\.venv\Scripts\python.exe"
set "HTTPS_SETUP=%ROOT%\custom_chat_app\generate_local_https_cert.py"
set "HTTPS_CERT=%ROOT%\custom_chat_app\certs\chat-server-cert.pem"
set "HTTPS_KEY=%ROOT%\custom_chat_app\certs\chat-server-key.pem"
set "HTTPS_CA=%ROOT%\custom_chat_app\certs\local-dev-ca.crt"
set "LLM_BACKEND=llamacpp"
set "LLAMA_CPP_BASE_URL=http://127.0.0.1:18080/v1"
set "LLAMA_CPP_MODEL=keer-llamacpp-test"
set "LLAMA_CPP_MODELFILE=C:\Users\admin\Documents\ollama-models\modelfile"
set "OLLAMA_WARMUP_ENABLED=0"
set "TTS_TURBO_WARMUP_ENABLED=1"
set "PHONE_IP="

if exist "%ROOT%\stop_chat_server.cmd" call "%ROOT%\stop_chat_server.cmd"

echo Starting llama.cpp backend on 127.0.0.1:%LLAMA_PORT%...
start "llama.cpp" /min "%ROOT%\restart_llamacpp_server.cmd"

echo Waiting for llama.cpp to be ready...
set "READY="
for /L %%I in (1,1,60) do (
    netstat -ano | findstr ":%LLAMA_PORT% " | findstr LISTENING >nul
    if not errorlevel 1 (
        set "READY=1"
        goto :llama_ready
    )
    timeout /t 1 /nobreak >nul
)

:llama_ready
if not defined READY (
    echo llama.cpp did not come up on port %LLAMA_PORT%.
    exit /b 1
)

echo Checking port %PORT%...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":%PORT% " ^| findstr LISTENING') do (
    echo Stopping process %%P using port %PORT%...
    taskkill /PID %%P /F >nul 2>&1
)
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'custom_chat_app.server:app|custom_chat_app.run_chat_server|server:app.*8002' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

if exist "%HTTPS_SETUP%" (
    echo Preparing local HTTPS certificate...
    "%PYTHON%" "%HTTPS_SETUP%"
    if exist "%HTTPS_CA%" echo Local dev CA is available at %HTTPS_CA%
)

for /f %%I in ('powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 ^| Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254*' } ^| Select-Object -ExpandProperty IPAddress -First 1)"') do (
    set "PHONE_IP=%%I"
)

cd /d "%ROOT%"
echo Python runtime: %PYTHON%
if exist "%HTTPS_CERT%" if exist "%HTTPS_KEY%" (
    echo Starting chat server on 0.0.0.0:%PORT% using llama.cpp over HTTPS...
    echo Backend URL: %LLAMA_CPP_BASE_URL%
    echo PC URL: https://127.0.0.1:%PORT%
    if defined PHONE_IP echo Phone URL: https://%PHONE_IP%:%PORT%
    echo Android CA file to install: %HTTPS_CA%
    echo.
    set "CHAT_SERVER_HOST=0.0.0.0"
    set "CHAT_SERVER_PORT=%PORT%"
    set "CHAT_SSL_CERTFILE=%HTTPS_CERT%"
    set "CHAT_SSL_KEYFILE=%HTTPS_KEY%"
    "%PYTHON%" -m custom_chat_app.run_chat_server
) else (
    echo HTTPS certificate not found, falling back to HTTP.
    echo Starting chat server on 0.0.0.0:%PORT% using llama.cpp...
    echo Backend URL: %LLAMA_CPP_BASE_URL%
    if defined PHONE_IP echo Phone URL: http://%PHONE_IP%:%PORT%
    echo.
    set "CHAT_SERVER_HOST=0.0.0.0"
    set "CHAT_SERVER_PORT=%PORT%"
    set "CHAT_SSL_CERTFILE="
    set "CHAT_SSL_KEYFILE="
    "%PYTHON%" -m custom_chat_app.run_chat_server
)
