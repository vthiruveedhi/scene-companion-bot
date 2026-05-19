"""Windows-friendly launcher for the custom chat app."""

import asyncio
import os
import sys


if "AppData\\Roaming\\uv\\python" in sys.executable and os.getenv("CHAT_ALLOW_UV_PYTHON", "0") != "1":
    raise SystemExit(
        "Refusing to start chat server with uv-managed Python because it triggers the Windows Proactor shutdown bug.\n"
        "Use .\\restart_chat_server.cmd or run with:\n"
        "C:\\Users\\admin\\AppData\\Local\\Programs\\ComfyUI\\resources\\ComfyUI\\.venv\\Scripts\\python.exe -m custom_chat_app.run_chat_server"
    )

if sys.platform.startswith("win") and hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def main() -> None:
    try:
        import uvicorn
    except ImportError as exc:
        raise SystemExit("uvicorn is required to run the chat server.") from exc

    from custom_chat_app.server import app

    host = os.getenv("CHAT_SERVER_HOST", "0.0.0.0")
    port = int(os.getenv("CHAT_SERVER_PORT", "8002"))
    ssl_certfile = os.getenv("CHAT_SSL_CERTFILE") or None
    ssl_keyfile = os.getenv("CHAT_SSL_KEYFILE") or None

    print(f"Starting Chat Server with uvicorn on {host}:{port}")
    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info",
        loop="asyncio",
        ssl_certfile=ssl_certfile,
        ssl_keyfile=ssl_keyfile,
    )


if __name__ == "__main__":
    main()
