# Codebase Guide â€” Custom Chat App

> Update: the live push-to-talk voice feature and `/voice_live/*` endpoints were removed on April 10, 2026. References to `voice_live.py`, `voice_live_service`, or voice-live routes below are historical and should be treated as stale until this guide is refreshed.

> **Rating: 5/10** â€” Feature-rich and working, but 5,400+ lines in a single file with 15+ global mutable variables, no tests, hardcoded paths, and one `import` inside a hot-path function (`extract_characters_from_history`). See the Refactor Plan section for the target structure.

---

## Overview

A FastAPI-based roleplay chatbot server that connects:
- A local LLM (either **Ollama** or **llama.cpp**) for character dialogue
- **ComfyUI** for AI image generation
- **Chatterbox Turbo** TTS worker for voice synthesis
- A **Whisper**-based voice live STT pipeline

The character is named **Keer**, talking to a user named **Lucky**.
The app tracks wardrobe, scene state, rolling memory, and generates contextual images.

---

## File Structure (current â€” monolith)

```
custom_chat_app/
â”œâ”€â”€ server.py           â† 5,473-line monolith (everything)
â”œâ”€â”€ voice_live.py       â† Whisper STT + VoiceLive service (separate, clean)
â”œâ”€â”€ tts_turbo_worker.py â† Chatterbox TTS subprocess worker
â”œâ”€â”€ generate_local_https_cert.py
â”œâ”€â”€ static/             â† Frontend assets (index.html, JS, CSS)
â”œâ”€â”€ tts_output/         â† Generated WAV files
â”œâ”€â”€ tts_reference/      â† Voice reference audio
â”œâ”€â”€ logs/               â† TTS worker logs
â”œâ”€â”€ certs/              â† HTTPS certificates
â”œâ”€â”€ backups/            â† Auto-rotating JSON backups
â”œâ”€â”€ sessions.json       â† Persisted sessions
â”œâ”€â”€ scene_memory.json   â† Persisted scene/wardrobe state
â”œâ”€â”€ chat_history.json   â† Legacy flat history
â””â”€â”€ tts_cache.json      â† TTS audio cache index
```

---

## Global Mutable State

All of these live at module level in `server.py`. This is the main architectural problem.

| Variable | Type | Purpose |
|----------|------|---------|
| `chat_history` | `list` | Last 20 `{role, content}` dicts â€” sent as LLM context |
| `scene_memory` | `dict` | Full scene state: wardrobe, setting, character, image state, memory |
| `sessions` | `list` | All chat sessions (full message history + scene snapshots) |
| `current_session_id` | `str\|None` | Active session ID |
| `tts_cache` | `dict` | SHA1-keyed TTS audio cache entries |
| `httpx_client` | `AsyncClient` | Shared HTTP client (initialized on startup) |
| `tts_worker_start_lock` | `asyncio.Lock` | Prevents multiple simultaneous worker starts |
| `image_jobs` | `dict` | In-progress/finished image generation jobs |
| `latest_image_job_id` | `str\|None` | Most recent image job ID |
| `tts_jobs` | `dict` | In-progress/finished TTS jobs |
| `long_term_memory_cache` | `dict` | Cached result of expensive memory rebuild |
| `last_json_backup_at` | `dict` | Timestamp of last backup per JSON file |
| `last_tts_cleanup_at` | `float` | Timestamp of last TTS file cleanup |
| `tts_cleanup_task` | `asyncio.Task\|None` | Background cleanup task |

---

## Configuration (env vars, with defaults)

| Variable | Default | Meaning |
|----------|---------|---------|
| `LLM_BACKEND` | `ollama` | `ollama` or `llamacpp` |
| `OLLAMA_URL` | `http://127.0.0.1:11434/api/generate` | Ollama endpoint |
| `OLLAMA_MODEL` | `gemma3:4b` | Primary model |
| `OLLAMA_FALLBACK_MODEL` | `gemma:2b` | Used if primary OOMs |
| `OLLAMA_CHAT_NUM_CTX` | `4096` | Token context window |
| `OLLAMA_CHAT_NUM_PREDICT` | `380` | Max tokens per chat reply |
| `OLLAMA_IMAGE_NUM_PREDICT` | `180` | Max tokens for image prompt |
| `CHAT_CONTEXT_MESSAGE_LIMIT` | `10` | How many messages to include in LLM context |
| `LLAMA_CPP_BASE_URL` | `http://127.0.0.1:18080/v1` | llama.cpp OpenAI-compat endpoint |
| `LLAMA_CPP_MODEL` | `local-chat-model` | Model name sent in payload |
| `LLAMA_CPP_MODELFILE` | `...ollama-models/modelfile` | Path to Ollama-style modelfile for system prompt + params |
| `COMFYUI_HOST` | `127.0.0.1` | ComfyUI host |
| `COMFYUI_PORT` | `8188` | ComfyUI port |
| `COMFYUI_IMAGE_WORKFLOW_PATHS` | `...\Downloads\z-image-lighting.json;...\workflow_api\z-image-final-app-api.json` | Semicolon-separated image workflows checked in order |
| `IMAGE_PROMPT_STYLE` | `natural` | `natural` for full-sentence Z-Image prompts, or tag-style fallback |
| `IMAGE_LORA_TRIGGER` | `style-token` | Trigger prefix added to natural-language image prompts |
| `IMAGE_CHARACTER_TRIGGER` | `woman877` | Character identity token inserted into natural-language image prompts |
| `COMFYUI_BLOCKED_LORA_NAME` | `blocked_lora_placeholder.safetensors` | Placeholder for blocked LoRA nodes in the loaded workflow |
| `COMFYUI_BLOCKED_LORA_STRENGTH` | `0.9` | Strength used for the blocked placeholder path |
| `COMFYUI_LIGHTNING_LORA_NAME` | `Zed_Turbo_Lightning.safetensors` | Expected lightning/turbo LoRA in the image workflow; logged at generation time |
| `TTS_TURBO_WORKER_HOST/PORT` | `127.0.0.1:8011` | Chatterbox TTS worker |
| `TTS_TURBO_REFERENCE_AUDIO` | `...chatterbox_demo_female_2.wav` | Voice cloning reference |
| `ROLLING_SUMMARY_MAX_ITEMS` | `14` | Rolling summary storage limit |
| `ROLLING_SUMMARY_VISIBLE_ITEMS` | `6` | Rolling summary visible in prompt |
| `PINNED_MEMORY_MAX_ITEMS` | `6` | Max pinned memory items per bucket |
| `MEMORY_RECENT_MESSAGE_KEEP` | `8` | Messages kept verbatim before summarizing |

---

## Code Sections in `server.py`

### Lines 1â€“30 â€” Imports
Standard library + FastAPI + httpx + websockets + voice_live.

### Lines 31â€“223 â€” Compiled Regex Patterns
Pre-compiled patterns for:
- `CONTENT_SAFETY_REGEX` â€” detects blocked words for image gating
- `THOUGHT_TAG_REGEX` â€” strips `<think>` reasoning from LLM output
- Clothing regexes: `TOP_CLOTHING_REGEX`, `BOTTOM_CLOTHING_REGEX`, `FULL_OUTFIT_REGEX`, etc.
- `IMAGE_*_REGEX` â€” image request/output detection
- TTS tag regexes: `BRACKET_TTS_TAG_REGEX`, `INLINE_TTS_TOKEN_REGEX`, etc.
- `POSE_HINT_REGEX`, `WARDROBE_CHANGE_REGEX`, etc.

### Lines 226â€“329 â€” Scene Memory Schema
- `_default_scene_memory()` â€” returns the full empty dict schema
- `merge_scene_memory(saved)` â€” merges saved dict with fresh defaults (migration safety)
- `load_llamacpp_modelfile(path)` â€” reads Ollama-style MODELFILE, extracts SYSTEM prompt + PARAMETER values

### Lines 331â€“470 â€” App Init + Config
- FastAPI app created
- All `os.getenv()` constants assigned to module-level variables
- `LLAMA_CPP_CONFIG` loaded immediately
- `voice_live_service` instantiated

### Lines 473â€“677 â€” JSON Utilities + TTS Cleanup Scheduler
- `mark_memory_dirty()` â€” resets long-term memory cache
- `maybe_snapshot_json_file(path)` â€” creates rotating backups of JSON files
- `write_json_atomic(path, payload)` â€” atomic write via temp file + os.replace
- `load_scene_memory()`, `load_tts_cache()`, `save_tts_cache()`
- `cleanup_tts_storage()` â€” removes old WAV files by TTL + count + size limits
- `maybe_schedule_tts_cleanup()` â€” schedules cleanup as background task
- `retry_with_backoff(coro_func)` â€” exponential backoff async helper

### Lines 708â€“1082 â€” TTS Text Processing (Pure Functions)
These are pure functions â€” **ideal candidates for their own module**.

- `strip_private_reasoning(text)` â€” removes `<think>` blocks and channel tags from model output
- `can_speak_message(text)` â€” returns False for image status lines and system messages
- `normalize_tts_source_text(text)` â€” cleans text for TTS input
- `extract_tts_text(text, dialogue_only)` â€” extracts quoted dialogue or full text
- `build_tts_request_content(text, voice_mode)` â€” builds TTS payload with segments
- `extract_mixed_tts_segments(text)` â€” splits text into `{role, text}` dialogue/narration segments
- `enrich_assistant_expression_tags(text)` â€” injects `[sigh]`, `[laugh]` etc. based on surrounding prose
- `normalize_inline_tts_tags(text)` â€” canonicalizes `[chuckles]` â†’ `[chuckle]` etc.
- `canonicalize_tts_tag_text(text)` â€” validates and normalizes a bracket TTS tag
- `infer_visible_expression_tag(text)` â€” detects expression from prose, returns tag
- All helper functions: `looks_like_narration_line`, `truncate_tts_segments`, `inject_tag_into_first_quote`, etc.

**TTS Tag System**: The app uses `[tag]` syntax for Chatterbox's expressive TTS:
- Supported: `chuckle`, `sigh`, `groan`, `gasp`, `hum`, `soft cry`, `laugh`, `whispering`, etc.
- `TTS_TAG_ALIASES` maps common variants (e.g. `laughs` â†’ `laugh`)
- `EMOJI_TTS_TAGS` maps emoji to bracket tags

### Lines 1083â€“1172 â€” TTS Cache
- `build_tts_cache_key(tts_text, voice_mode)` â€” SHA1 hash of content + voice settings
- `get_cached_tts_entry(tts_text, voice_mode)` â€” returns cache entry if file still exists
- `store_tts_cache_entry(...)` â€” saves entry to cache and triggers cleanup
- `_resolve_cached_audio_path(entry)` â€” resolves relative path based on engine type

### Lines 1173â€“1704 â€” TTS Synthesis + Jobs
- `synthesize_tts_response(raw_text, ...)` â€” main TTS function: check cache â†’ turbo â†’ ComfyUI fallback
- `generate_turbo_tts(tts_text, audio_prompt_path)` â€” calls the turbo worker HTTP API
- `generate_turbo_tts_for_segments(segments)` â€” generates multi-segment audio, combines WAVs
- `combine_turbo_wav_files(segment_outputs, output_path)` â€” merges WAV files with gap
- `generate_comfy_tts(tts_text, client_id)` â€” uses ComfyUI ChatterboxTTS workflow as fallback
- `ensure_turbo_worker_running()` â€” starts worker subprocess if not running
- `run_tts_job(job_id, raw_text, ...)` â€” background task managing a TTS job through its lifecycle
- `set_tts_job_state(job_id, status, ...)` / `prune_tts_jobs()` â€” job state management

### Lines 1706â€“1836 â€” Session + Chat History Persistence
- `save_scene_memory()` / `_async_save_scene_memory()` â€” saves scene_memory dict to JSON
- `save_sessions()` / `load_sessions()` â€” full session list persistence
- `save_chat_history()` / `save_chat_history_async()` â€” legacy flat history save
- `ensure_session()` â€” creates default session if none exists
- `sync_globals_from_session(session)` â€” restores `chat_history` and `scene_memory` from a session
- `persist_current_session()` â€” snapshots current state into the active session
- `append_session_message(role, content, ...)` â€” adds a message to the active session

### Lines 1837â€“1965 â€” Character Extraction + Wardrobe Inference
- `extract_characters_from_history(messages)` â€” âš ï¸ has `import re` inside loop (bug/smell)
- `_clean_wardrobe_phrase(color, item)` â€” normalizes color + clothing to string
- `_wardrobe_has_explicit_state(wardrobe)` â€” checks if wardrobe has any values set
- `_sync_wardrobe_exposure_flags(wardrobe)` â€” syncs coverage flags
- `_classify_clothing_context(lowered_text, match_start)` â€” decides if clothing is worn/held/removed based on prefix
- `_extract_latest_clothing_signal(text, regex)` â€” finds the last match with removal/worn classification
- `_extract_latest_full_outfit_signal(text)` â€” same for full-outfit patterns
- `infer_location_from_text(text)` â€” keyword match for setting (beach, bedroom, office, etc.)

### Lines 1967â€“2115 â€” Scene Correction + Commands
- `parse_scene_correction_command(text)` â€” parses `/fix key=value` or `[[scene: ...]]` commands
- `_normalize_scene_correction_key(raw_key)` â€” maps aliases (`s`, `t`, `look`) to canonical keys
- `apply_scene_correction(updates)` â€” applies parsed updates to `scene_memory`
- `is_scene_status_command(text)` â€” detects `/scene` or `/state`
- `is_outfit_status_command(text)` â€” detects `/outfit` or `/wardrobe`
- `parse_director_note_command(text)` â€” detects `/director <note>`
- `add_director_note(note)` â€” adds to `scene_memory["director_notes"]`
- `build_director_notes_text()` / `build_help_text()` â€” text formatters

### Lines 2118â€“2800 â€” Long-Term Memory System
This is the most complex part. It auto-extracts and manages:
- **Pinned Memory** (3 buckets: instructions, preferences, facts)
  - Auto-extracted from user messages with keywords like "remember", "I like", "my name is"
  - Can be manually pinned/unpinned via `/memory pin facts: ...`
- **Rolling Summary** â€” bullet points of older conversation (beyond `MEMORY_RECENT_MESSAGE_KEEP`)
- **Relevant Memory** â€” token-overlap search to surface older moments relevant to the current message
- **Story State** â€” auto-derived tone (playful/tense/close), active goal, open loops, promises

Key functions:
- `get_long_term_memory_data(force)` â€” main rebuild function, expensive, cached
- `refresh_long_term_memory(force)` â€” applies cache result to `scene_memory`
- `build_long_term_memory_block(message)` â€” assembles the full memory text block for prompts
- `build_pinned_memory_text()` / `build_rolling_summary_text()` / `build_relevant_memory_text(message)`
- `collect_pinned_memory_from_text(role, text, pinned)` â€” extracts auto-pin candidates
- `derive_story_state(entries)` â€” tone scoring, goal/loop/promise extraction
- `build_memory_bullet(role, text)` â€” `"Lucky: ..."` or `"Keer: ..."` snippet for rolling summary

### Lines 2800â€“3124 â€” Memory Commands
- `parse_memory_command(text)` â€” parses `/memory [action]` commands
- `pin_memory_item(bucket, value)` â€” manually pins to instructions/preferences/facts
- `unpin_memory_item(bucket, target)` â€” removes by index or exact text
- `add_summary_memory_item(value)` / `remove_summary_memory_item(target)` â€” manual summary edits
- `clear_memory_target(target)` â€” clears a memory bucket
- `reset_memory_overrides()` â€” nukes all manual edits
- `handle_memory_command(command)` â€” dispatcher for all `/memory` subcommands
- `build_memory_status_text()` / `build_memory_status_payload()` â€” formatted output for UI

### Lines 3126â€“3265 â€” Scene Status + Stuck Prompt
- `build_stuck_prompt(message, context_str)` â€” builds a special "unstick the scene" prompt
- `build_outfit_status_text()` â€” formats current wardrobe as `[Current outfit: ...]`
- `build_scene_status_text()` â€” formats full scene state
- `apply_scene_correction(updates)` â€” writes updates to wardrobe + image_state

### Lines 3267â€“3564 â€” Character State Update (from text)
- `update_character_state_from_text(text, wants_image)` â€” main function called on every user/assistant message. Extracts clothes, location, visual cues, and updates `scene_memory`.
- `update_image_visual_state_from_text(text)` â€” updates pose, camera, expression, lighting, action, held object, seat position
- `build_compact_scene_state()` â€” one-liner summary of current scene for prompt prefix
- `build_visual_state_summary()` â€” formats image_state for image prompt
- `build_wardrobe_summary()` â€” formats wardrobe for image anchor
- `message_requests_wardrobe_change(text)` / `build_wardrobe_continuity_instruction(message)` â€” decides whether to lock or update outfit in image prompts

### Lines 3565â€“3632 â€” Image Prompt Utilities
- `build_filtered_image_context(messages, limit)` â€” cleans chat history for image prompts
- `normalize_image_prompt_text(text)` â€” normalizes LLM image output
- `build_visual_anchor_prefix(message, prompt_body)` â€” prepends missing scene anchors (character name, setting, outfit) to image prompts

### Lines 3634â€“3855 â€” LLM Backends
- `generate_with_ollama(prompt)` â€” convenience wrapper
- `generate_with_ollama_options(prompt, num_ctx, num_predict)` â€” calls Ollama OR llama.cpp
- `stream_with_ollama(prompt, ...)` â€” async generator of cumulative streamed reply text
- `build_ollama_payload(model, prompt, ...)` â€” Ollama API JSON body
- `build_llamacpp_payload(prompt, ...)` â€” llama.cpp OpenAI-compat JSON body (NOW: proper multi-turn messages array)
- `warmup_ollama()` â€” sends a tiny "hi" to load the model into VRAM on startup

### Lines 3857â€“3998 â€” Voice Live (STT â†’ LLM â†’ TTS)
- `build_voice_live_fallback_prompt(message, context_str)` â€” compact fallback prompt for voice
- `collect_streamed_llm_reply(prompt, num_predict)` â€” fully collects a streamed reply
- `create_voice_live_turn(transcript, language, input_meta)` â€” full voice pipeline: prompt â†’ LLM â†’ enrich tags â†’ save

### Lines 4000â€“4106 â€” Startup / Shutdown
- `startup_event()` â€” loads sessions, memory, TTS cache; creates httpx client; warms up TTS + LLM
- `shutdown_event()` â€” saves memory, closes HTTP client

### Lines 4107â€“4132 â€” Pydantic Request Models
- `ChatRequest` â€” `{message: str}`
- `ImageJobRequest` â€” `{message, persist_user_message}`
- `RegenerateImageRequest` â€” `{final_prompt}`
- `TTSRequest` â€” `{text, dialogue_only, voice_mode, message_id}`
- `MemoryActionRequest` â€” `{action, bucket, value, target}`

### Lines 4134â€“4720 â€” Image Generation
- `generate_comfy_image_stream(image_prompt, client_id)` â€” async generator: submits to ComfyUI WS, yields `{type: progress/image/error}`
- `create_image_job(message, persist_user_message)` â€” creates background job for image gen
- `create_regenerate_image_job(final_prompt)` â€” regenerate with existing prompt
- `is_generic_image_request(text)` / `has_image_trigger(text)` / `strip_image_trigger(text)` â€” detects/normalizes image requests
- `extract_image_prompt_from_response(text)` â€” extracts `[IMAGE: ...]` from LLM reply
- `resolve_image_prompt_raw(message, llm_reply)` â€” picks model or fallback prompt
- `finalize_image_prompt(raw, message)` â€” adds anchor prefix + quality tags
- `build_image_prompt_fallback(message)` â€” rule-based fallback if LLM gives empty image prompt

### Lines 4458â€“4619 â€” Prompt Builders
- `build_image_ollama_prompt(message, context_str)` â€” prompt for image tag generation (MODE 2)
- `build_chat_ollama_prompt(message, context_str, voice_reply)` â€” **MAIN CHAT PROMPT**: persona + scene + memory + response shape + TTS rules + conversation history
- `build_stuck_prompt(message, context_str)` â€” /stuck variant with story nudge guidance

### Lines 4783â€“5419 â€” API Routes
| Route | Method | Description |
|-------|--------|-------------|
| `/` | GET | Serves `index.html` |
| `/chat` | POST | Main chat endpoint (streaming NDJSON) |
| `/chat_history` | GET | Returns flat chat history |
| `/scene_status` | GET | Current scene + wardrobe + memory state |
| `/memory_status` | GET | Detailed memory payload |
| `/memory_action` | POST | Programmatic memory editing |
| `/sessions` | GET/POST | List or create sessions |
| `/sessions/current` | GET | Active session |
| `/sessions/{id}` | GET | Single session |
| `/sessions/{id}/activate` | POST | Switch active session |
| `/image_jobs` | POST | Submit image generation job |
| `/image_jobs/latest` | GET | Latest job status |
| `/image_jobs/{id}` | GET | Job status by ID |
| `/image_jobs/regenerate` | POST | Regenerate existing image |
| `/tts` | POST | Synchronous TTS (returns audio immediately) |
| `/tts_jobs` | POST | Async TTS job |
| `/tts_jobs/{id}` | GET | TTS job status |
| `/tts_audio/{filename}` | GET | Serve generated WAV |
| `/audio/{filename}` | GET | Proxy audio from ComfyUI |
| `/image/{filename}` | GET | Proxy image from ComfyUI |
| `/voice_live/status` | GET | STT service status |
| `/voice_live/turn` | POST | Full voice turn (upload audio â†’ transcript â†’ reply â†’ TTS) |

---

## How a Chat Reply Is Built (Full Flow)

```
POST /chat {message: "Mam are you traveling alone?"}
    â”‚
    â”œâ”€ Parse special commands (/fix, /director, /scene, /memory, /stuck)
    â”‚
    â”œâ”€ chat_history.append({role: user, content: message})
    â”œâ”€ append_session_message("user", ...)
    â”œâ”€ update_character_state_from_text(message)     â† wardrobe/scene inference
    â”‚
    â”œâ”€ Build context_str from last 10 messages
    â”œâ”€ build_chat_ollama_prompt(message, context_str)
    â”‚       â”œâ”€ persona_block  ("You are Keer...")
    â”‚       â”œâ”€ scene_prefix   ("Current Scene State: ...")
    â”‚       â”œâ”€ memory_prefix  (story state + pinned memory + rolling summary + relevant)
    â”‚       â”œâ”€ reply_shape_guidance
    â”‚       â”œâ”€ tts_tag_guidance
    â”‚       â””â”€ "Conversation History:\n...\nUser: ...\nAssistant:"
    â”‚
    â”œâ”€ stream_with_ollama(prompt)                    â† streams tokens
    â”‚       â””â”€ build_llamacpp_payload(prompt)        â† if LLM_BACKEND=llamacpp
    â”‚               â”œâ”€ system: modelfile_system + scene/memory context
    â”‚               â””â”€ messages: [...history turns..., {role:user, content:last_msg}]
    â”‚
    â”œâ”€ strip_private_reasoning(reply)                â† removes <think> blocks
    â”œâ”€ enrich_assistant_expression_tags(reply)       â† injects [sigh], [laugh] etc.
    â”œâ”€ update_character_state_from_text(reply)       â† update wardrobe from reply
    â”œâ”€ chat_history.append({role: assistant, content: reply})
    â”œâ”€ append_session_message("assistant", ...)
    â””â”€ save_scene_memory()
```

---

## Known Issues / Code Smells

| Issue | Location | Impact |
|-------|----------|--------|
| `import re as regex_module` inside function loop | `extract_characters_from_history` L1844 | Minor perf, style |
| 5,473 lines in one file | entire server.py | Maintainability |
| 15+ module-level mutable globals | L387â€“437 | Hard to test/debug |
| Hardcoded file paths | L380, L362, L371 | Must use env vars |
| No unit tests | â€” | Risky to change |
| Commented-out dead code | L432â€“434 | Clutter |
| `assistant` role message added to context for `/stuck` but never shown to user | L4861 | Subtle logic gap |
| `VOICE_LIVE_REPLY_NUM_PREDICT` calculated at import time from `OLLAMA_CHAT_NUM_PREDICT` | L346â€“347 | Env override order dependency |

---

## Target Module Structure (Refactor Plan)

```
custom_chat_app/
â”œâ”€â”€ server.py          â† FastAPI app + routes only (~500 lines)
â”œâ”€â”€ config.py          â† All env vars + constants (no state)
â”œâ”€â”€ state.py           â† All mutable globals (import this, mutate attrs)
â”œâ”€â”€ models.py          â† Pydantic request models
â”œâ”€â”€ regex_patterns.py  â† All compiled re.compile() patterns
â”œâ”€â”€ utils.py           â† write_json_atomic, retry_with_backoff, backup utils
â”œâ”€â”€ memory/
â”‚   â”œâ”€â”€ __init__.py
â”‚   â”œâ”€â”€ scene.py       â† scene/wardrobe/visual-state update + query
â”‚   â”œâ”€â”€ long_term.py   â† rolling summary, pinned memory, story state, cache
â”‚   â””â”€â”€ commands.py    â† /memory, /fix, /director, /stuck command handlers
â”œâ”€â”€ llm/
â”‚   â”œâ”€â”€ __init__.py
â”‚   â”œâ”€â”€ backends.py    â† ollama/llamacpp payload + stream + warmup
â”‚   â””â”€â”€ prompts.py     â† build_chat_ollama_prompt, build_image_ollama_prompt
â”œâ”€â”€ tts/
â”‚   â”œâ”€â”€ __init__.py
â”‚   â”œâ”€â”€ text.py        â† TTS text extraction, normalization, segments (pure)
â”‚   â”œâ”€â”€ cache.py       â† TTS audio cache management
â”‚   â”œâ”€â”€ synthesis.py   â† turbo worker, ComfyUI fallback
â”‚   â””â”€â”€ jobs.py        â† TTS job queue
â”œâ”€â”€ image/
â”‚   â”œâ”€â”€ __init__.py
â”‚   â”œâ”€â”€ comfy.py       â† ComfyUI image stream generator
â”‚   â””â”€â”€ jobs.py        â† image job management
â””â”€â”€ sessions/
    â”œâ”€â”€ __init__.py
    â””â”€â”€ manager.py     â† session CRUD, chat_history sync, persistence
```

The key trick for globals: use `state.py` as a plain module with module-level attributes.
All other modules do `from custom_chat_app import state` and mutate `state.chat_history`, `state.scene_memory`, etc.
This avoids the `global` keyword problem because Python resolves module attribute mutations correctly.

