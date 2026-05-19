"""
config.py â€” All environment variable configuration for the chat app.

Import from here instead of reading os.getenv() in scattered places:
    from custom_chat_app.config import LLM_BACKEND, OLLAMA_URL, ...

Note: This module reads env vars at import time (same as server.py does today).
      set env vars BEFORE importing this module.
"""
import os
import re
from pathlib import Path

# ---------------------------------------------------------------------------
# LLM backend
# ---------------------------------------------------------------------------
LLM_BACKEND = os.getenv("LLM_BACKEND", "ollama").strip().lower()
if LLM_BACKEND not in {"ollama", "llamacpp"}:
    LLM_BACKEND = "ollama"

# Ollama
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/generate")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gemma3:4b")
OLLAMA_FALLBACK_MODEL = os.getenv("OLLAMA_FALLBACK_MODEL", "gemma:2b")
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")
OLLAMA_CHAT_NUM_CTX = int(os.getenv("OLLAMA_CHAT_NUM_CTX", "4096"))
OLLAMA_IMAGE_NUM_CTX = int(os.getenv("OLLAMA_IMAGE_NUM_CTX", str(OLLAMA_CHAT_NUM_CTX)))
OLLAMA_CHAT_NUM_PREDICT = int(os.getenv("OLLAMA_CHAT_NUM_PREDICT", "380"))
OLLAMA_IMAGE_NUM_PREDICT = int(os.getenv("OLLAMA_IMAGE_NUM_PREDICT", "180"))
OLLAMA_WARMUP_ENABLED = os.getenv("OLLAMA_WARMUP_ENABLED", "1").strip().lower() not in {"0", "false", "no"}

# llama.cpp
LLAMA_CPP_BASE_URL = os.getenv("LLAMA_CPP_BASE_URL", "http://127.0.0.1:18080/v1").rstrip("/")
LLAMA_CPP_MODEL = os.getenv("LLAMA_CPP_MODEL", "local-chat-model")
LLAMA_CPP_MODELFILE = os.getenv(
    "LLAMA_CPP_MODELFILE",
    r"C:\Users\admin\Documents\ollama-models\modelfile",
)

# Context
CHAT_CONTEXT_MESSAGE_LIMIT = int(os.getenv("CHAT_CONTEXT_MESSAGE_LIMIT", "10"))

# ---------------------------------------------------------------------------
# ComfyUI
# ---------------------------------------------------------------------------
COMFYUI_HOST = os.getenv("COMFYUI_HOST", "127.0.0.1")
COMFYUI_PORT = os.getenv("COMFYUI_PORT", "8188")
COMFYUI_SERVER = f"{COMFYUI_HOST}:{COMFYUI_PORT}"
COMFYUI_URL = f"http://{COMFYUI_SERVER}"
COMFYUI_WS = f"ws://{COMFYUI_SERVER}/ws?clientId="

# ---------------------------------------------------------------------------
# Filesystem paths
# ---------------------------------------------------------------------------
APP_DIR = Path(__file__).resolve().parent

TTS_TURBO_PYTHON = os.getenv(
    "TTS_TURBO_PYTHON",
    r"C:\Users\admin\AppData\Local\Programs\ComfyUI\resources\ComfyUI\.venv\Scripts\python.exe",
)
TTS_TURBO_WORKER_HOST = os.getenv("TTS_TURBO_WORKER_HOST", "127.0.0.1")
TTS_TURBO_WORKER_PORT = int(os.getenv("TTS_TURBO_WORKER_PORT", "8011"))
TTS_TURBO_WORKER_URL = os.getenv(
    "TTS_TURBO_WORKER_URL",
    f"http://{TTS_TURBO_WORKER_HOST}:{TTS_TURBO_WORKER_PORT}",
)
TTS_TURBO_REFERENCE_AUDIO = os.getenv(
    "TTS_TURBO_REFERENCE_AUDIO",
    r"C:\Users\admin\AppData\Local\Programs\ComfyUI\resources\ComfyUI\input\chatterbox_demo_female_2.wav",
)
TTS_TURBO_NARRATION_REFERENCE_AUDIO = TTS_TURBO_REFERENCE_AUDIO
TTS_TURBO_CACHE_DIR = os.getenv("TTS_TURBO_CACHE_DIR", str(APP_DIR / ".hf_cache"))
TTS_TURBO_OUTPUT_DIR = Path(os.getenv("TTS_TURBO_OUTPUT_DIR", str(APP_DIR / "tts_output")))
TTS_TURBO_LOG_DIR = Path(os.getenv("TTS_TURBO_LOG_DIR", str(APP_DIR / "logs")))
TTS_TURBO_WARMUP_ENABLED = (
    os.getenv("TTS_TURBO_WARMUP_ENABLED", "0").strip().lower() not in {"0", "false", "no"}
)
TTS_TURBO_SEGMENT_GAP_MS = max(0, int(os.getenv("TTS_TURBO_SEGMENT_GAP_MS", "180")))

TTS_WORKFLOW_PATHS = [
    r"c:\Users\admin\AppData\Local\Programs\ComfyUI\resources\ComfyUI\workflow_api\chatterbox_tts_api.json",
]
COMFYUI_ROOT_DIR = Path(
    os.getenv("COMFYUI_ROOT_DIR", str(Path(TTS_WORKFLOW_PATHS[0]).resolve().parent.parent))
)
COMFYUI_OUTPUT_DIR = Path(os.getenv("COMFYUI_OUTPUT_DIR", str(COMFYUI_ROOT_DIR / "output")))

# ---------------------------------------------------------------------------
# Memory system
# ---------------------------------------------------------------------------
MEMORY_RECENT_MESSAGE_KEEP = max(4, int(os.getenv("MEMORY_RECENT_MESSAGE_KEEP", "8")))
ROLLING_SUMMARY_MAX_ITEMS = max(4, int(os.getenv("ROLLING_SUMMARY_MAX_ITEMS", "14")))
ROLLING_SUMMARY_VISIBLE_ITEMS = max(2, int(os.getenv("ROLLING_SUMMARY_VISIBLE_ITEMS", "6")))
RELEVANT_MEMORY_MAX_ITEMS = max(1, int(os.getenv("RELEVANT_MEMORY_MAX_ITEMS", "4")))
PINNED_MEMORY_MAX_ITEMS = max(2, int(os.getenv("PINNED_MEMORY_MAX_ITEMS", "6")))
MEMORY_SNIPPET_CHAR_LIMIT = max(80, int(os.getenv("MEMORY_SNIPPET_CHAR_LIMIT", "180")))
MEMORY_STORY_OPEN_LOOP_MAX_ITEMS = max(1, int(os.getenv("MEMORY_STORY_OPEN_LOOP_MAX_ITEMS", "3")))
MEMORY_STORY_PROMISE_MAX_ITEMS = max(1, int(os.getenv("MEMORY_STORY_PROMISE_MAX_ITEMS", "3")))
MEMORY_STORY_MESSAGE_WINDOW = max(4, int(os.getenv("MEMORY_STORY_MESSAGE_WINDOW", "12")))
MEMORY_STOPWORDS = {
    "about", "after", "again", "all", "also", "always", "and", "any", "are", "around",
    "back", "because", "been", "before", "being", "both", "but", "call", "came", "come",
    "could", "did", "does", "doing", "dont", "down", "each", "even", "feel", "felt", "for",
    "from", "get", "gets", "getting", "got", "had", "has", "have", "having", "her", "here",
    "hers", "him", "his", "how", "ill", "im", "into", "just", "keep", "kind", "lets", "like",
    "little", "look", "made", "make", "many", "maybe", "more", "most", "much", "need", "now",
    "off", "okay", "onto", "only", "other", "our", "out", "over", "really", "right", "same",
    "say", "says", "see", "seems", "should", "show", "some", "still", "such", "take", "than",
    "that", "thats", "the", "their", "them", "then", "there", "these", "they", "thing", "this",
    "those", "through", "too", "under", "until", "very", "want", "wants", "was", "were", "what",
    "when", "where", "which", "while", "with", "would", "yeah", "yes", "you", "your",
}

# ---------------------------------------------------------------------------
# JSON backup / TTS cleanup
# ---------------------------------------------------------------------------
JSON_BACKUP_DIR = APP_DIR / "backups"
JSON_BACKUP_INTERVAL_SECONDS = max(60, int(os.getenv("JSON_BACKUP_INTERVAL_SECONDS", "900")))
JSON_BACKUP_MAX_FILES = max(1, int(os.getenv("JSON_BACKUP_MAX_FILES", "4")))

TTS_CACHE_CLEANUP_INTERVAL_SECONDS = max(60, int(os.getenv("TTS_CACHE_CLEANUP_INTERVAL_SECONDS", "900")))
TTS_CACHE_TTL_SECONDS = max(3600, int(os.getenv("TTS_CACHE_TTL_SECONDS", str(7 * 24 * 60 * 60))))
TTS_CACHE_MAX_ENTRIES = max(20, int(os.getenv("TTS_CACHE_MAX_ENTRIES", "120")))
TTS_OUTPUT_TTL_SECONDS = max(3600, int(os.getenv("TTS_OUTPUT_TTL_SECONDS", str(7 * 24 * 60 * 60))))
TTS_OUTPUT_MAX_FILES = max(20, int(os.getenv("TTS_OUTPUT_MAX_FILES", "120")))
TTS_OUTPUT_MAX_BYTES = max(64 * 1024 * 1024, int(os.getenv("TTS_OUTPUT_MAX_BYTES", str(512 * 1024 * 1024))))

# ---------------------------------------------------------------------------
# TTS job queue
# ---------------------------------------------------------------------------
TTS_JOB_TERMINAL_STATUSES: frozenset[str] = frozenset({"ready", "error"})
TTS_JOB_MAX_RECENT = max(1, int(os.getenv("TTS_JOB_MAX_RECENT", "5")))
TTS_JOB_TTL_SECONDS = max(60, int(os.getenv("TTS_JOB_TTL_SECONDS", "300")))

# ---------------------------------------------------------------------------
# TTS tag data (used by tts/text.py and server.py)
# ---------------------------------------------------------------------------
SUPPORTED_TTS_TAGS: frozenset[str] = frozenset({
    "advertisement", "angry", "chuckle", "clear throat", "cough", "crying",
    "dramatic", "fear", "gasp", "groan", "happy", "laugh", "narration",
    "sarcastic", "shush", "sigh", "sniff", "surprised", "whispering",
})

TTS_TAG_ALIASES: dict[str, str] = {
    "angrily": "angry", "chuckles": "chuckle", "chuckling": "chuckle",
    "clearthroat": "clear throat", "coughed": "cough", "coughing": "cough",
    "cries": "crying", "cry": "crying", "dramatically": "dramatic",
    "gasping": "gasp", "groans": "groan", "groaning": "groan",
    "laughing": "laugh", "laughs": "laugh", "smile": "happy", "smiles": "happy",
    "smiling": "happy", "soft smile": "happy", "bright smile": "happy",
    "warm smile": "happy", "hum": "groan", "hums": "groan", "humming": "groan",
    "soft hum": "groan", "soft hum": "groan", "mmm": "groan",
    "mmmm": "groan", "hmmmm": "groan", "hmm": "groan", "hmmm": "groan",
    "hm": "groan", "pant": "gasp", "pants": "gasp", "panting": "gasp",
    "soft breath": "sigh", "breath": "sigh", "hitch": "gasp", "hitches": "gasp",
    "hitching": "gasp", "breath hitch": "gasp", "breath catches": "gasp",
    "breath catching": "gasp", "sarcasm": "sarcastic", "wink": "chuckle",
    "winks": "chuckle", "winking": "chuckle", "playful": "chuckle",
    "shushing": "shush", "sighed": "sigh", "sighing": "sigh",
    "sniffing": "sniff", "surprise": "surprised", "thinking": "groan",
    "soft cry": "crying", "soft cries": "crying", "soft crying": "crying",
    "soft soft cry": "crying", "soft cry": "crying", "whisper": "whispering",
    "whispers": "whispering", "whispered": "whispering", "murmur": "whispering",
    "murmurs": "whispering", "murmuring": "whispering", "softly": "whispering",
    "soft": "whispering",
}

EMOJI_TTS_TAGS: dict[str, str] = {
    "ðŸ˜Š": "[smile]", "ðŸ™‚": "[smile]", "â˜º": "[smile]", "â˜ºï¸": "[smile]",
    "ðŸ˜„": "[laugh]", "ðŸ˜": "[laugh]", "ðŸ˜‚": "[laugh]", "ðŸ¤£": "[laugh]",
    "ðŸ˜‰": "[wink]", "ðŸ˜": "[playful]", "ðŸ˜®": "[surprised]", "ðŸ˜¯": "[surprised]",
    "ðŸ˜²": "[gasp]", "ðŸ˜¢": "[crying]", "ðŸ˜­": "[crying]", "ðŸ¤«": "[shush]",
    "ðŸ¤§": "[sniff]", "ðŸ¤”": "[hmm]", "ðŸ‘½": "[surprised]",
}

