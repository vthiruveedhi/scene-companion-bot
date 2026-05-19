# Next AI Handoff

This repository is being prepared for a public GitHub push as a PG-13 ComfyUI chat/image assistant project.

## Current Project Shape

- `custom_chat_app/` - FastAPI chat application, static UI, session helpers, TTS helpers, and local runtime utilities.
- `custom_chat_app/static/` - Browser UI files.
- `custom_chat_app/tts/` - Text cleanup and TTS helper code.
- `custom_chat_app/sessions/` - Session manager package.
- `restart_chat_server_llamacpp.cmd` - Starts the chat server using llama.cpp mode.
- `restart_chat_server_ollama.cmd` - Starts the chat server using Ollama mode.
- `restart_llamacpp_server.cmd` - Starts the llama.cpp backend.
- `start_ngrok_tunnel.cmd`, `stop_ngrok_tunnel.cmd`, `show_ngrok_tunnel_url.cmd` - Optional tunnel helpers.
- `diagnose_comfyui.py` - Local ComfyUI diagnostic helper.
- `readme.md` - Minimal user-facing readme placeholder.
- `NEXT_AI_HANDOFF.md` - This file.

## Cleanup Done

- Removed old explicit chat history and backup files from `custom_chat_app/`.
- Reset runtime state:
  - `custom_chat_app/sessions.json`
  - `custom_chat_app/scene_memory.json`
- Sanitized `custom-slang`.
- Removed old backup copies of `custom_chat_app/server.py`.
- Updated `.gitignore` to exclude local runtime data, generated media, model weights, TTS output, caches, logs, certs, secrets, and local binaries.
- Updated `custom_chat_app/server.py` with a PG-13 content safety block for chat and image generation.
- Updated static memory preset options to remove explicit wardrobe/body-state options.
- Updated docs to replace old explicit image/LoRA naming with neutral blocked-placeholder naming.

## Public Repo Safety Notes

Do not commit or push:

- `custom_chat_app/secrets/`
- `custom_chat_app/certs/`
- `custom_chat_app/logs/`
- `custom_chat_app/bin/`
- `custom_chat_app/.hf_cache/`
- generated images/videos/audio
- model weights or LoRA files
- runtime chat/session history

The current `.gitignore` is intended to block those paths.

## Verification Already Run

Syntax check:

```powershell
python -m py_compile custom_chat_app\server.py custom_chat_app\regex_patterns.py custom_chat_app\state.py custom_chat_app\tts\text.py
```

Explicit-content scans were run across the repo, including ignored files except `.git/`.

Legacy naming scans were also run for old unsafe identifiers and model trigger names.

Both content scans returned no matches after cleanup. Keep future scan commands out of committed docs if they contain literal blocked words.

## GitHub Push Context

- Current branch is the default git branch; consider renaming to `main` before publishing if desired.
- Existing remote: `origin -> https://github.com/laptopadmin9-afk/chatbot.git`
- GitHub CLI (`gh`) is not installed in this environment.
- Network access may require approval because the sandbox could not connect to GitHub without escalation.
- If creating a brand-new public repo is still required, install/use `gh` or create it manually on GitHub, then update `origin` before pushing.

Recommended repo name if creating a new one: `pg13-comfy-chat-app`.
