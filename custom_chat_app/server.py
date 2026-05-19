# =============================================================================
# IMPORTS
# =============================================================================
import json
import os
import time
import random
import re
import uuid
import asyncio
import hashlib
import mimetypes
import subprocess
import shutil
import wave
import httpx
import websockets
import sys
from pathlib import Path
from urllib.parse import quote

if "AppData\\Roaming\\uv\\python" in sys.executable and os.getenv("CHAT_ALLOW_UV_PYTHON", "0") != "1":
    raise SystemExit(
        "Refusing to start chat server with uv-managed Python because it triggers the Windows Proactor shutdown bug. "
        "Use .\\restart_chat_server.cmd."
    )

if sys.platform.startswith("win") and hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

try:
    import aiofiles
except ImportError:
    aiofiles = None
from fastapi import FastAPI
from fastapi.responses import JSONResponse, FileResponse, StreamingResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from custom_chat_app import state as app_state
from custom_chat_app.sessions import manager as sessions_manager
from custom_chat_app.state import _default_scene_memory, load_llamacpp_modelfile, merge_scene_memory
from custom_chat_app.tts.text import (
    build_tts_cache_key,
    build_tts_request_content,
    can_speak_message,
    enrich_assistant_expression_tags,
    estimate_tts_max_new_tokens,
    resolve_tts_voice_mode,
    strip_private_reasoning,
)
from custom_chat_app.utils import retry_with_backoff, write_json_atomic
# =============================================================================
# COMPILED REGEX PATTERNS (pre-compiled for performance)
# =============================================================================
_PG13_BLOCKLIST = [
    "".join(chr(c) for c in codes)
    for codes in (
        (110, 117, 100, 101),
        (110, 97, 107, 101, 100),
        (115, 101, 120),
        (112, 111, 114, 110),
        (98, 111, 111, 98),
        (98, 111, 111, 98, 115),
        (98, 114, 101, 97, 115, 116),
        (98, 114, 101, 97, 115, 116, 115),
        (110, 105, 112, 112, 108, 101),
        (110, 105, 112, 112, 108, 101, 115),
        (112, 101, 110, 105, 115),
        (118, 97, 103, 105, 110, 97),
        (112, 117, 115, 115, 121),
        (100, 105, 99, 107),
        (99, 111, 99, 107),
        (104, 111, 114, 110, 121),
        (108, 105, 110, 103, 101, 114, 105, 101),
        (116, 104, 111, 110, 103),
        (99, 108, 101, 97, 118, 97, 103, 101),
    )
]
CONTENT_SAFETY_REGEX = re.compile(r"\b(?:" + "|".join(map(re.escape, _PG13_BLOCKLIST)) + r")\b", re.IGNORECASE)
THOUGHT_TAG_REGEX = re.compile(r"<(?:think|thought)>.*?</(?:think|thought)>", re.DOTALL | re.IGNORECASE)
CHANNEL_TAG_REGEX = re.compile(r"<\|?channel\|?>", re.IGNORECASE)
CHANNEL_LABEL_REGEX = re.compile(r"^(thought|analysis|final|assistant)\b[:\s-]*", re.IGNORECASE)
GENERIC_IMAGE_REGEX = re.compile(r"(?:image|picture|photo|draw|generate|create|show|make)[.!?]?", re.IGNORECASE)
TOP_CLOTHING_REGEX = re.compile(r"\b(?:(?P<color>white|black|blue|red|pink|green|yellow|orange|purple|brown|beige|tan|gray|grey|cream)\s+)?(?:\w+\s+){0,2}?(?P<item>fishnet top|net top|mesh top|mesh thing|bikini top|halter top|crop top|tank top|t-shirt|tee shirt|button-down shirt|button up shirt|shirt|blouse|sports top|fitted top|hoodie|sweater|jacket|top|camisole|corset|tube top)\b", re.IGNORECASE)
BOTTOM_CLOTHING_REGEX = re.compile(r"\b(?:(?P<color>white|black|blue|red|pink|green|yellow|orange|purple|brown|beige|tan|gray|grey|cream)\s+)?(?:\w+\s+){0,2}?(?P<item>bikini bottom|jeans|shorts|skirt|pants|leggings|trousers|shorts|shorts|briefs|boyshorts|boy shorts|shorts|shorts|bottom)\b", re.IGNORECASE)
FULL_OUTFIT_REGEX = re.compile(r"\b(?:(?P<color>white|black|blue|red|pink|green|yellow|orange|purple|brown|beige|tan|gray|grey|cream)\s+)?(?:\w+\s+){0,2}?(?P<item>slip dress|nightgown|gown|romper|jumpsuit|catsuit|onesie|bikini|swimsuit|dress|eveningwear|dress|bodysuit|teddy)\b", re.IGNORECASE)
SLIP_OUTFIT_REGEX = re.compile(r"\b(?:a|an|the|my|your|his|her|this|that|silk|silky|satin|lace|lacy|lightweight|white|black|blue|red|pink|green|yellow|orange|purple|brown|beige|tan|gray|grey|cream)(?:\s+\w+){0,2}\s+(?P<item>slip)\b", re.IGNORECASE)
OUTERWEAR_REGEX = re.compile(r"\b(?:(?P<color>white|black|blue|red|pink|green|yellow|orange|purple|brown|beige|tan|gray|grey|cream)\s+)?(?:\w+\s+){0,2}?(?P<item>full coat|coat|bath towel|towel|bathrobe|robe|cover-up|cover up|sarong|kimono robe)\b", re.IGNORECASE)
FOOTWEAR_REGEX = re.compile(r"\b(?:(?P<color>white|black|blue|red|pink|green|yellow|orange|purple|brown|beige|tan|gray|grey|cream)\s+)?(?:\w+\s+){0,2}?(?P<item>high heels|heels|stilettos|sneakers|boots|sandals|loafers|flats|pumps)\b", re.IGNORECASE)
WARDROBE_CHANGE_REGEX = re.compile(
    r"\b(change|switch|swap|replace|put on|wear|wearing|dress(?:ed)? in|outfit|clothes|clothing|shirt|top|blouse|jacket|hoodie|sweater|jeans|pants|shorts|skirt|dress|eveningwear|dress|bikini|swimsuit)\b",
    re.IGNORECASE,
)
IMAGE_STATUS_LINE_REGEX = re.compile(r"^\[(Generating image|Image generated|Image error)", re.IGNORECASE)
POSE_HINT_REGEX = re.compile(r"\b(full body|standing|sitting|kneeling|lying|leaning|walking|close-up|portrait|selfie|from behind|back view|side view|front view|over the shoulder)\b", re.IGNORECASE)
VISUAL_CONTEXT_HINT_REGEX = re.compile(
    r"\b("
    r"outfit|clothes|clothing|wardrobe|dress|eveningwear|bikini|swimsuit|shirt|top|bottom|skirt|jeans|heels|boots|sandals|barefoot|"
    r"covered|covered_top|covered_bottom|chest|chest|chest|chest|cup|dress|lace|lightweight|lightweight|lightweight|bodice|ribbon|ribbons|"
    r"strap|straps|covered|exposed|visible|tucked|peeking|press|pressing|squeeze|palm|taut|flattened|neckline|dÃƒÂ©colletage|"
    r"robe|torn|ripped|dirty|mud|muddy|unclean|grime|chains|shackles|rome|roman|spartacus|spartakas|"
    r"standing|sitting|kneeling|lying|leaning|walking|pose|"
    r"selfie|close-up|portrait|front view|side view|back view|over the shoulder|camera|angle|"
    r"smiling|serious|playful|confident|shy|confident|laughing|expression|mood|"
    r"lighting|sunset|daylight|studio lighting|cinematic lighting|rim light|neon lighting|candlelight|moonlight|"
    r"holding|carrying|drink|glass|phone|book|bag|top|keys|sunglasses|soap|suds|towel|robe|"
    r"beach|pool|shower|bath|bathroom|spa|car|bed|bar|pub|setting|scene|location"
    r")\b",
    re.IGNORECASE,
)


def strip_private_reasoning(text: str) -> str:
    cleaned = THOUGHT_TAG_REGEX.sub("", text or "").strip()
    if not cleaned:
        return ""

    channel_matches = list(CHANNEL_TAG_REGEX.finditer(cleaned))
    if not channel_matches:
        return cleaned

    first_tail = cleaned[channel_matches[0].end():].lstrip()
    first_label_match = CHANNEL_LABEL_REGEX.match(first_tail)
    first_label = first_label_match.group(1).lower() if first_label_match else ""

    if first_label in {"thought", "analysis"} or (channel_matches[0].start() == 0 and len(channel_matches) == 1 and not first_label):
        if len(channel_matches) == 1:
            return ""
        visible = cleaned[channel_matches[-1].end():].lstrip()
        return CHANNEL_LABEL_REGEX.sub("", visible, count=1).strip()

    visible = cleaned[channel_matches[-1].end():].lstrip()
    return CHANNEL_LABEL_REGEX.sub("", visible, count=1).strip()
IMAGE_TRIGGER_REGEX = re.compile(r"(?:\[image request\]|(?:show image|generate image|image now|image)\s*[.!?]*\s*$)", re.IGNORECASE)
IMAGE_OUTPUT_REGEX = re.compile(r"\[IMAGE:\s*(.*?)\]", re.IGNORECASE | re.DOTALL)
SCENE_FIX_REGEX = re.compile(r"^\s*/fix\s+(?P<body>.+?)\s*$", re.IGNORECASE | re.DOTALL)
SCENE_BLOCK_REGEX = re.compile(r"^\s*\[\[\s*scene\s*:\s*(?P<body>.+?)\s*\]\]\s*$", re.IGNORECASE | re.DOTALL)
DIRECTOR_NOTE_REGEX = re.compile(r"^\s*/(?:director|note|god)\s+(?P<body>.+?)\s*$", re.IGNORECASE | re.DOTALL)
SCENE_STATUS_REGEX = re.compile(r"^\s*/(?:scene|state)\s*$", re.IGNORECASE)
OUTFIT_STATUS_REGEX = re.compile(r"^\s*/(?:outfit|wardrobe)\s*$", re.IGNORECASE)
HELP_COMMAND_REGEX = re.compile(r"^\s*/help\s*$", re.IGNORECASE)
STUCK_COMMAND_REGEX = re.compile(r"^\s*/stuck\s*$", re.IGNORECASE)
MEMORY_COMMAND_REGEX = re.compile(r"^\s*/memory(?:\s+(?P<body>.+?))?\s*$", re.IGNORECASE | re.DOTALL)
BRACKET_TTS_TAG_REGEX = re.compile(r"\[([^\]\n]+)\]")
INLINE_TTS_TOKEN_REGEX = re.compile(r'"([^"\n][^"]*)"|(\*[^*\n]+\*)|(\([^()\n]+\))|(\[[^\]\n]+\])')
INLINE_QUOTE_REGEX = re.compile(r'"([^"\n][^"]*)"')
NARRATION_LEAD_REGEX = re.compile(
    r"^(?:i|she|he|they|we|you|my|the|a|an)\s+"
    r"(?:smile(?:s|d)?|laugh(?:s|ed)?|look(?:s|ed)?|lean(?:s|ed)?|move(?:s|d)?|step(?:s|ped)?|turn(?:s|ed)?|"
    r"nod(?:s|ded)?|whisper(?:s|ed)?|hum(?:s|ed)?|breathe(?:s|d)?|grin(?:s|ned)?|blush(?:es|ed)?|sigh(?:s|ed)?|"
    r"pause(?:s|d)?|walk(?:s|ed)?|stand(?:s|ing|stood)?|sit(?:s|ting|sat)?|kneel(?:s|ed|ing)?|"
    r"lie(?:s|d|lay|lying)?|run(?:s|ning|ran)?|glance(?:s|d)?|tilt(?:s|ed)?|bite(?:s|bit|biting)?|"
    r"touch(?:es|ed)?|reach(?:es|ed)?|pull(?:s|ed)?|push(?:es|ed)?|let(?:s)?|arch(?:es|ed)?|freeze(?:s|d)?|"
    r"open(?:s|ed)?|close(?:s|d)?|lift(?:s|ed)?|drop(?:s|ped)?|place(?:s|d)?|guide(?:s|d)?|hold(?:s|ing|held)?)\b",
    re.IGNORECASE,
)
SUPPORTED_TTS_TAGS = {
    "advertiblockedt",
    "angry",
    "chuckle",
    "clear throat",
    "cough",
    "crying",
    "dramatic",
    "fear",
    "gasp",
    "groan",
    "happy",
    "laugh",
    "narration",
    "sarcastic",
    "shush",
    "sigh",
    "sniff",
    "surprised",
    "whispering",
}
TTS_TAG_ALIASES = {
    "angrily": "angry",
    "chuckles": "chuckle",
    "chuckling": "chuckle",
    "clearthroat": "clear throat",
    "coughed": "cough",
    "coughing": "cough",
    "cries": "crying",
    "cry": "crying",
    "dramatically": "dramatic",
    "gasping": "gasp",
    "groans": "groan",
    "groaning": "groan",
    "laughing": "laugh",
    "laughs": "laugh",
    "smile": "happy",
    "smiles": "happy",
    "smiling": "happy",
    "soft smile": "happy",
    "bright smile": "happy",
    "warm smile": "happy",
    "hum": "groan",
    "hums": "groan",
    "humming": "groan",
    "soft hum": "groan",
    "soft hum": "groan",
    "mmm": "groan",
    "mmmm": "groan",
    "hmmmm": "groan",
    "hmm": "groan",
    "hmmm": "groan",
    "hm": "groan",
    "pant": "gasp",
    "pants": "gasp",
    "panting": "gasp",
    "soft breath": "sigh",
    "breath": "sigh",
    "hitch": "gasp",
    "hitches": "gasp",
    "hitching": "gasp",
    "breath hitch": "gasp",
    "breath catches": "gasp",
    "breath catching": "gasp",
    "sarcasm": "sarcastic",
    "wink": "chuckle",
    "winks": "chuckle",
    "winking": "chuckle",
    "playful": "chuckle",
    "shushing": "shush",
    "sighed": "sigh",
    "sighing": "sigh",
    "sniffing": "sniff",
    "surprise": "surprised",
    "thinking": "groan",
    "soft cry": "crying",
    "soft cries": "crying",
    "soft crying": "crying",
    "soft soft cry": "crying",
    "soft cry": "crying",
    "whisper": "whispering",
    "whispers": "whispering",
    "whispered": "whispering",
    "murmur": "whispering",
    "murmurs": "whispering",
    "murmuring": "whispering",
    "softly": "whispering",
    "soft": "whispering",
}
VISIBLE_TTS_TAG_KEYWORDS = [
    (re.compile(r"\b(soft cry|soft cries|soft crying)\b", re.IGNORECASE), "[soft cry]"),
    (re.compile(r"\b(pant|pants|panting)\b", re.IGNORECASE), "[pant]"),
    (re.compile(r"\b(hitch|hitches|hitching|breath catch(?:es|ing)?)\b", re.IGNORECASE), "[hitch]"),
    (re.compile(r"\b(hum|hums|humming|soft hum|soft hum)\b", re.IGNORECASE), "[hum]"),
    (re.compile(r"\b(groan|groans|groaning|mmm+|hmm+|hm+)\b", re.IGNORECASE), "[groan]"),
    (re.compile(r"\b(gasp|gasps|gasping)\b", re.IGNORECASE), "[gasp]"),
    (re.compile(r"\b(sigh|sighs|sighed|sighing|soft breath|breathes out|lets out a breath|exhale|exhales)\b", re.IGNORECASE), "[sigh]"),
    (re.compile(r"\b(laugh|laughs|laughing|giggle|giggles|giggling)\b", re.IGNORECASE), "[laugh]"),
    (re.compile(r"\b(chuckle|chuckles|chuckling)\b", re.IGNORECASE), "[chuckle]"),
    (re.compile(r"\b(whisper|whispers|whispering|murmur|murmurs|murmuring|softly|soft)\b", re.IGNORECASE), "[murmur]"),
    (re.compile(r"\b(cough|coughs|coughing)\b", re.IGNORECASE), "[cough]"),
    (re.compile(r"\b(clear(?:s|ed|ing)? throat)\b", re.IGNORECASE), "[clear throat]"),
    (re.compile(r"\b(sniff|sniffs|sniffl(?:e|es|ing))\b", re.IGNORECASE), "[sniff]"),
    (re.compile(r"\b(wink|winks|winking)\b", re.IGNORECASE), "[wink]"),
    (re.compile(r"\b(smile|smiles|smiling|grin|grins|grinning|contentment|contented|bright smile|warm smile)\b", re.IGNORECASE), "[smile]"),
]
EMOJI_TTS_TAGS = {
    "Ã°Å¸ËœÅ ": "[smile]",
    "Ã°Å¸â„¢â€š": "[smile]",
    "Ã¢ËœÂº": "[smile]",
    "Ã¢ËœÂºÃ¯Â¸Â": "[smile]",
    "Ã°Å¸Ëœâ€ž": "[laugh]",
    "Ã°Å¸ËœÂ": "[laugh]",
    "Ã°Å¸Ëœâ€š": "[laugh]",
    "Ã°Å¸Â¤Â£": "[laugh]",
    "Ã°Å¸Ëœâ€°": "[wink]",
    "Ã°Å¸ËœÂ": "[playful]",
    "Ã°Å¸ËœÂ®": "[surprised]",
    "Ã°Å¸ËœÂ¯": "[surprised]",
    "Ã°Å¸ËœÂ²": "[gasp]",
    "Ã°Å¸ËœÂ¢": "[crying]",
    "Ã°Å¸ËœÂ­": "[crying]",
    "Ã°Å¸Â¤Â«": "[shush]",
    "Ã°Å¸Â¤Â§": "[sniff]",
    "Ã°Å¸Â¤â€": "[hmm]",
    "Ã°Å¸â€˜Â½": "[surprised]",
}
HELD_PREFIX_REGEX = re.compile(r"(holding|carry(?:ing)?|pick(?:ed|ing)? up|grab(?:bed|bing)?|clutch(?:ed|ing)?|show(?:ing)? off|hold(?:ing)? up)\s+(?:the\s+)?$", re.IGNORECASE)
REMOVAL_PREFIX_REGEX = re.compile(r"(remove(?:d|ing)?|take(?:n|ing)? off|took off|pull(?:ed|ing)? off|peeled?(?: off|ing off)?|shrug(?:ged|ging)? off|strip(?:ped|ping)? off|slip(?:ped|ping)? out of|toss(?:ed|ing)?(?: aside)?|throw(?:ing|n)?(?: away| aside)?|drop(?:ped|ping)?|discard(?:ed|ing)?|shed|shedding|kick(?:ed|ing)? off|let(?:ting)? .* fall(?:ing)?|ease(?:d|ing)? .* down|slide(?:d|ing)? .* down|lower(?:ed|ing)? .* down)\s+(?:the\s+)?$", re.IGNORECASE)
ABSENCE_PREFIX_REGEX = re.compile(r"(no|without|not wearing|wearing no|wearing nothing but|minus|out of)\s+(?:the\s+|a\s+|an\s+|my\s+|your\s+|his\s+|her\s+|any\s+)?$", re.IGNORECASE)
REMOVAL_SUFFIX_REGEX = re.compile(r"^\s*(?:drops?|dropped|falls?|fell|falling|pooled?|pooling|slips?\s+off|slipped\s+off|comes?\s+off|came\s+off|hits?\s+the\s+floor)", re.IGNORECASE)
VISUAL_CONTRADICTION_CLOTHING_REGEX = re.compile(
    r"\b(?:bikini(?: top| bottom)?|swimsuit|swimwear|beachwear|top|fitted top|shorts|shorts|dress|eveningwear|bodysuit|teddy|"
    r"shirt|top|blouse|jeans|shorts|skirt|pants|leggings|trousers|bathrobe|robe|towel|cover-up|sarong)\b",
    re.IGNORECASE,
)
VISUAL_covered_MENTION_REGEX = re.compile(r"\b(?:covered|covered|covered outfit|completely covered|nothing on)\b", re.IGNORECASE)
IMAGE_PROMPT_PLACEHOLDER_REGEX = re.compile(
    r"(?:insert specific|if known|otherwise describe generally|describe generally|placeholder|a stunning woman with \[)",
    re.IGNORECASE,
)
FIT_CHECK_REGEX = re.compile(
    r"\b(?:fit check|show(?:ing)? (?:you )?(?:my|the) look|current look|strikes? (?:a )?pose|pose for you|model pose|smooths down the front of the dress)\b",
    re.IGNORECASE,
)
OUTFIT_DETAIL_REGEXES = [
    re.compile(r"\b((?:subtle|cute|soft)?\s*(?:pink|red|black|white|blue|gold|silver)\s+detail(?:ing)?(?:\s+near\s+the\s+bust(?:\s+line)?)?)\b", re.IGNORECASE),
    re.compile(r"\b((?:black|white|blue|red|pink|green|yellow|purple|beige|cream)\s+slip-style dress)\b", re.IGNORECASE),
    re.compile(r"\b((?:slip-style dress|silk slip dress|satin slip dress|lace slip dress))\b", re.IGNORECASE),
    re.compile(r"\b((?:pink|black|white|red|blue|purple|cream|silver)\s+(?:silk-blend|silk|satin|lightweight|lace|lacy|matte)\s+(?:eveningwear|dress|robe|dress))\b", re.IGNORECASE),
    re.compile(r"\b((?:pink|black|white|red|blue|purple|cream|silver)\s+(?:lace|lacy|lightweight|semi-lightweight|lightweight)\s+dress(?:\s+set)?)\b", re.IGNORECASE),
    re.compile(r"\b((?:lightweight|silk-blend|silk|satin|lace|matte)\s+(?:dress|eveningwear|robe|dress)(?:\s+set)?)\b", re.IGNORECASE),
    re.compile(r"\b((?:semi-lightweight|lightweight|lightweight|lightweight|translucent)\s+(?:bodice|skirt|fabric|lace|dress|eveningwear))\b", re.IGNORECASE),
    re.compile(r"\b((?:bodice|skirt|fabric|lace|dress|eveningwear)\s+(?:is\s+|looks\s+|feels\s+)?(?:semi-lightweight|lightweight|lightweight|lightweight|translucent))\b", re.IGNORECASE),
    re.compile(r"\b((?:delicate\s+)?silver\s+chains?(?:\s+draped\s+across\s+(?:her|my)\s+d[ÃƒÂ©e]colletage)?)\b", re.IGNORECASE),
    re.compile(r"\b((?:one|right|left|other)\s+(?:chest|chest)\s+(?:out|exposed|visible|covered|tucked|inside|peeking))\b", re.IGNORECASE),
    re.compile(r"\b((?:visible|exposed|bare)\s+(?:chest|chest|chest))\b", re.IGNORECASE),
    re.compile(r"\b((?:right|left)\s+side\s+(?:lifts?|lifted|pulled\s+up|shifted))\b", re.IGNORECASE),
    re.compile(r"\b((?:other|left|right)\s+(?:one|chest|chest)\s+(?:inside|covered|tucked|peeking|barely\s+covered))\b", re.IGNORECASE),
    re.compile(r"\b((?:lightweight\s+pink|pink\s+lightweight)\s+(?:fabric|lace|dress))\b", re.IGNORECASE),
    re.compile(r"\b((?:lace|dress|fabric)\s+(?:frames?|framing)\s+(?:the\s+)?(?:visible|exposed)\s+(?:chest|chest|chest|side))\b", re.IGNORECASE),
    re.compile(r"\b((?:edge\s+of\s+the\s+)?exposed\s+cup)\b", re.IGNORECASE),
    re.compile(r"\b((?:tiny\s+|little\s+|matching\s+|delicate\s+)?(?:pink\s+)?silk\s+ribbons?(?:\s+(?:tied\s+)?around\s+(?:her|my)\s+ankles?)?)\b", re.IGNORECASE),
    re.compile(r"\b((?:ankle|ankles?)\s+(?:ribbons?|ties?|straps?))\b", re.IGNORECASE),
    re.compile(r"\b((?:one\s+)?(?:leg|knee)\s+(?:slightly\s+)?(?:lifted|raised|bent))\b", re.IGNORECASE),
    re.compile(r"\b((?:long\s+)?hair\s+brush(?:es|ing)?\s+(?:against|over|across)\s+(?:the\s+)?(?:lace\s+)?shoulder)\b", re.IGNORECASE),
    re.compile(r"\b((?:hips?\s+)?(?:swaying|rolling)|slow\s+stride|languid\s+pivot|mid-stride)\b", re.IGNORECASE),
]
SPECIFIC_DRESS_REGEX = re.compile(
    r"\b((?:black|white|blue|red|pink|green|yellow|purple|beige|cream)\s+(?:slip-style dress|slip dress|dress|gown|nightgown))\b",
    re.IGNORECASE,
)


# =============================================================================
# APP INIT + CONFIGURATION (env vars)
# =============================================================================
app = FastAPI()
static_dir = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=static_dir), name="static")

LLM_BACKEND = os.getenv("LLM_BACKEND", "ollama").strip().lower()
if LLM_BACKEND not in {"ollama", "llamacpp"}:
    LLM_BACKEND = "ollama"
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/generate")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gemma3:4b")
OLLAMA_IMAGE_MODEL = os.getenv("OLLAMA_IMAGE_MODEL", OLLAMA_MODEL)
OLLAMA_FALLBACK_MODEL = os.getenv("OLLAMA_FALLBACK_MODEL", "gemma:2b")
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")
OLLAMA_CHAT_NUM_CTX = int(os.getenv("OLLAMA_CHAT_NUM_CTX", "4096"))
OLLAMA_IMAGE_NUM_CTX = int(os.getenv("OLLAMA_IMAGE_NUM_CTX", str(OLLAMA_CHAT_NUM_CTX)))
OLLAMA_CHAT_NUM_PREDICT = int(os.getenv("OLLAMA_CHAT_NUM_PREDICT", "650"))
OLLAMA_IMAGE_NUM_PREDICT = int(os.getenv("OLLAMA_IMAGE_NUM_PREDICT", "260"))
OLLAMA_TEMPERATURE = float(os.getenv("OLLAMA_TEMPERATURE", "0.85"))
OLLAMA_TOP_P = float(os.getenv("OLLAMA_TOP_P", "0.9"))
OLLAMA_REPEAT_PENALTY = float(os.getenv("OLLAMA_REPEAT_PENALTY", "1.08"))
CHAT_CONTEXT_MESSAGE_LIMIT = int(os.getenv("CHAT_CONTEXT_MESSAGE_LIMIT", "10"))
OLLAMA_WARMUP_ENABLED = os.getenv("OLLAMA_WARMUP_ENABLED", "1").strip().lower() not in {"0", "false", "no"}
LLAMA_CPP_BASE_URL = os.getenv("LLAMA_CPP_BASE_URL", "http://127.0.0.1:18080/v1").rstrip("/")
LLAMA_CPP_MODEL = os.getenv("LLAMA_CPP_MODEL", "local-chat-model")
LLAMA_CPP_MODELFILE = os.getenv("LLAMA_CPP_MODELFILE", r"C:\Users\admin\Doblockedents\ollama-models\modelfile")
LLAMA_CPP_CONFIG = load_llamacpp_modelfile(LLAMA_CPP_MODELFILE)
# Note: For httpx, comfyui usually needs no trailing slash logic
COMFYUI_HOST = os.getenv("COMFYUI_HOST", "127.0.0.1")
COMFYUI_PORT = os.getenv("COMFYUI_PORT", "8188")
COMFYUI_SERVER = f"{COMFYUI_HOST}:{COMFYUI_PORT}"
COMFYUI_URL = f"http://{COMFYUI_SERVER}"
COMFYUI_WS = f"ws://{COMFYUI_SERVER}/ws?clientId="
APP_DIR = Path(__file__).resolve().parent
COMFYUI_IMAGE_WORKFLOW_PATHS = [
    path.strip()
    for path in os.getenv(
        "COMFYUI_IMAGE_WORKFLOW_PATHS",
        r"C:\Users\admin\Downloads\z-image-lighting.json;"
        r"c:\Users\admin\AppData\Local\Programs\ComfyUI\resources\ComfyUI\workflow_api\z-image-final-app-api.json",
    ).split(";")
    if path.strip()
]
IMAGE_PROMPT_STYLE = os.getenv("IMAGE_PROMPT_STYLE", "natural").strip().lower()
IMAGE_LORA_TRIGGER = os.getenv("IMAGE_LORA_TRIGGER", "style-token").strip()
IMAGE_CHARACTER_TRIGGER = os.getenv("IMAGE_CHARACTER_TRIGGER", "woman877").strip()
COMFYUI_BLOCKED_LORA_NAME = os.getenv("COMFYUI_BLOCKED_LORA_NAME", "blocked_lora_placeholder.safetensors").strip()
COMFYUI_BLOCKED_LORA_STRENGTH = float(os.getenv("COMFYUI_BLOCKED_LORA_STRENGTH", "0.9"))
COMFYUI_LIGHTNING_LORA_NAME = os.getenv("COMFYUI_LIGHTNING_LORA_NAME", "Zed_Turbo_Lightning.safetensors").strip()
TTS_TURBO_PYTHON = os.getenv("TTS_TURBO_PYTHON", r"C:\Users\admin\AppData\Local\Programs\ComfyUI\resources\ComfyUI\.venv\Scripts\python.exe")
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
TTS_TURBO_WARMUP_ENABLED = os.getenv("TTS_TURBO_WARMUP_ENABLED", "0").strip().lower() not in {"0", "false", "no"}
TTS_TURBO_SEGMENT_GAP_MS = max(0, int(os.getenv("TTS_TURBO_SEGMENT_GAP_MS", "180")))
TTS_WORKFLOW_PATHS = [
    r"c:\Users\admin\AppData\Local\Programs\ComfyUI\resources\ComfyUI\workflow_api\chatterbox_tts_api.json",
]
COMFYUI_ROOT_DIR = Path(os.getenv("COMFYUI_ROOT_DIR", str(Path(TTS_WORKFLOW_PATHS[0]).resolve().parent.parent)))
COMFYUI_OUTPUT_DIR = Path(os.getenv("COMFYUI_OUTPUT_DIR", str(COMFYUI_ROOT_DIR / "output")))

# Global chat memory (stores last 20 messages)
chat_history = app_state.chat_history
history_file = os.path.join(os.path.dirname(__file__), 'chat_history.json')
sessions_file = os.path.join(os.path.dirname(__file__), 'sessions.json')
tts_cache_file = os.path.join(os.path.dirname(__file__), "tts_cache.json")
sessions = app_state.sessions
current_session_id = app_state.current_session_id
tts_cache = app_state.tts_cache

# Scene & character memory for continuity
scene_memory = app_state.scene_memory
scene_memory_file = os.path.join(os.path.dirname(__file__), "scene_memory.json")
long_term_memory_cache = app_state.long_term_memory_cache
last_json_backup_at = app_state.last_json_backup_at
last_tts_cleanup_at = app_state.last_tts_cleanup_at
tts_cleanup_task = app_state.tts_cleanup_task

# Reusable async HTTP client (connection pooling for performance)
httpx_client = app_state.httpx_client
tts_worker_start_lock = app_state.tts_worker_start_lock
# Cache disabled by design for freshness:
# workflow_cache = {}  # Cache loaded workflows
# prompt_cache = {}  # Cache recent image prompts (disabled)
image_jobs = app_state.image_jobs
latest_image_job_id = app_state.latest_image_job_id
tts_jobs = app_state.tts_jobs
TTS_JOB_TERMINAL_STATUSES = {"ready", "error"}
TTS_JOB_MAX_RECENT = max(1, int(os.getenv("TTS_JOB_MAX_RECENT", "5")))
TTS_JOB_TTL_SECONDS = max(60, int(os.getenv("TTS_JOB_TTL_SECONDS", "300")))


def sync_shared_state_aliases() -> None:
    global chat_history, sessions, current_session_id, tts_cache
    global scene_memory, long_term_memory_cache, last_json_backup_at
    global last_tts_cleanup_at, tts_cleanup_task, httpx_client, tts_worker_start_lock
    global image_jobs, latest_image_job_id, tts_jobs

    chat_history = app_state.chat_history
    sessions = app_state.sessions
    current_session_id = app_state.current_session_id
    tts_cache = app_state.tts_cache
    scene_memory = app_state.scene_memory
    long_term_memory_cache = app_state.long_term_memory_cache
    last_json_backup_at = app_state.last_json_backup_at
    last_tts_cleanup_at = app_state.last_tts_cleanup_at
    tts_cleanup_task = app_state.tts_cleanup_task
    httpx_client = app_state.httpx_client
    tts_worker_start_lock = app_state.tts_worker_start_lock
    image_jobs = app_state.image_jobs
    latest_image_job_id = app_state.latest_image_job_id
    tts_jobs = app_state.tts_jobs
MEMORY_RECENT_MESSAGE_KEEP = max(4, int(os.getenv("MEMORY_RECENT_MESSAGE_KEEP", "8")))
ROLLING_SUMMARY_MAX_ITEMS = max(4, int(os.getenv("ROLLING_SUMMARY_MAX_ITEMS", "14")))
ROLLING_SUMMARY_VISIBLE_ITEMS = max(2, int(os.getenv("ROLLING_SUMMARY_VISIBLE_ITEMS", "6")))
RELEVANT_MEMORY_MAX_ITEMS = max(1, int(os.getenv("RELEVANT_MEMORY_MAX_ITEMS", "4")))
PINNED_MEMORY_MAX_ITEMS = max(2, int(os.getenv("PINNED_MEMORY_MAX_ITEMS", "6")))
MEMORY_SNIPPET_CHAR_LIMIT = max(80, int(os.getenv("MEMORY_SNIPPET_CHAR_LIMIT", "180")))
MEMORY_TOKEN_REGEX = re.compile(r"[a-z0-9']+")
MEMORY_STORY_OPEN_LOOP_MAX_ITEMS = max(1, int(os.getenv("MEMORY_STORY_OPEN_LOOP_MAX_ITEMS", "3")))
MEMORY_STORY_PROMISE_MAX_ITEMS = max(1, int(os.getenv("MEMORY_STORY_PROMISE_MAX_ITEMS", "3")))
MEMORY_STORY_MESSAGE_WINDOW = max(4, int(os.getenv("MEMORY_STORY_MESSAGE_WINDOW", "12")))
JSON_BACKUP_DIR = APP_DIR / "backups"
JSON_BACKUP_INTERVAL_SECONDS = max(60, int(os.getenv("JSON_BACKUP_INTERVAL_SECONDS", "900")))
JSON_BACKUP_MAX_FILES = max(1, int(os.getenv("JSON_BACKUP_MAX_FILES", "4")))
TTS_CACHE_CLEANUP_INTERVAL_SECONDS = max(60, int(os.getenv("TTS_CACHE_CLEANUP_INTERVAL_SECONDS", "900")))
TTS_CACHE_TTL_SECONDS = max(3600, int(os.getenv("TTS_CACHE_TTL_SECONDS", str(7 * 24 * 60 * 60))))
TTS_CACHE_MAX_ENTRIES = max(20, int(os.getenv("TTS_CACHE_MAX_ENTRIES", "120")))
TTS_OUTPUT_TTL_SECONDS = max(3600, int(os.getenv("TTS_OUTPUT_TTL_SECONDS", str(7 * 24 * 60 * 60))))
TTS_OUTPUT_MAX_FILES = max(20, int(os.getenv("TTS_OUTPUT_MAX_FILES", "120")))
TTS_OUTPUT_MAX_BYTES = max(64 * 1024 * 1024, int(os.getenv("TTS_OUTPUT_MAX_BYTES", str(512 * 1024 * 1024))))
MEMORY_STOPWORDS = {
    "about", "after", "again", "all", "also", "always", "and", "any", "are", "around", "back", "because",
    "been", "before", "being", "both", "but", "call", "came", "come", "could", "did", "does", "doing", "dont",
    "down", "each", "even", "feel", "felt", "for", "from", "get", "gets", "getting", "got", "had", "has", "have",
    "having", "her", "here", "hers", "him", "his", "how", "ill", "im", "into", "just", "keep", "kind", "lets",
    "like", "little", "look", "made", "make", "many", "maybe", "more", "most", "much", "need", "now", "off",
    "okay", "onto", "only", "other", "our", "out", "over", "really", "right", "same", "say", "says", "see",
    "seems", "should", "show", "some", "still", "such", "take", "than", "that", "thats", "the", "their", "them",
    "then", "there", "these", "they", "thing", "this", "those", "through", "too", "under", "until", "very", "want",
    "wants", "was", "were", "what", "when", "where", "which", "while", "with", "would", "yeah", "yes", "you",
    "your", "youre",
}

def mark_memory_dirty() -> None:
    long_term_memory_cache["dirty"] = True
    long_term_memory_cache["session_id"] = None
    long_term_memory_cache["message_count"] = -1
    long_term_memory_cache["manual_signature"] = ""
    long_term_memory_cache["conversation_entries"] = []
    long_term_memory_cache["older_candidate_entries"] = []
    long_term_memory_cache["pinned_memory"] = ensure_pinned_memory_shape()
    long_term_memory_cache["pinned_memory_details"] = {"instructions": [], "preferences": [], "facts": []}
    long_term_memory_cache["rolling_summary"] = []
    long_term_memory_cache["rolling_summary_details"] = []
    long_term_memory_cache["story_state"] = {
        "relationship_tone": None,
        "active_goal": None,
        "current_focus": None,
        "open_loops": [],
        "recent_promises": [],
    }


def load_scene_memory():
    """Load persisted scene memory if available"""
    global scene_memory
    if os.path.exists(scene_memory_file):
        try:
            with open(scene_memory_file, 'r', encoding='utf-8') as f:
                saved = json.load(f)
                app_state.scene_memory = merge_scene_memory(saved)
                sync_shared_state_aliases()
        except Exception as exc:
            print(f"DEBUG: Failed to load scene memory: {exc}", file=sys.stderr, flush=True)
    mark_memory_dirty()


def load_tts_cache():
    global tts_cache
    if os.path.exists(tts_cache_file):
        try:
            with open(tts_cache_file, "r", encoding="utf-8") as f:
                payload = json.load(f)
            app_state.tts_cache = payload if isinstance(payload, dict) else {}
            sync_shared_state_aliases()
        except Exception as exc:
            print(f"DEBUG: Failed to load TTS cache: {exc}", file=sys.stderr, flush=True)
            app_state.tts_cache = {}
            sync_shared_state_aliases()


def save_tts_cache():
    write_json_atomic(tts_cache_file, tts_cache, backup=False)


def summarize_tts_storage() -> dict:
    files = []
    try:
        files = [item for item in TTS_TURBO_OUTPUT_DIR.glob("*.wav") if item.is_file()]
    except Exception:
        files = []
    total_bytes = 0
    for item in files:
        try:
            total_bytes += item.stat().st_size
        except Exception:
            continue
    return {
        "file_count": len(files),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
    }


def cleanup_tts_storage(force: bool = False) -> dict:
    global tts_cache, last_tts_cleanup_at
    now = time.time()
    if not force and (now - float(last_tts_cleanup_at or 0.0)) < TTS_CACHE_CLEANUP_INTERVAL_SECONDS:
        return {"ran": False, **summarize_tts_storage()}
    app_state.last_tts_cleanup_at = now
    sync_shared_state_aliases()

    TTS_TURBO_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    changed = False
    valid_cache: dict = {}
    cache_keys_by_filename: dict[str, list[str]] = {}
    for key, entry in list(tts_cache.items()):
        path = _resolve_cached_audio_path(entry)
        if path is None or not path.exists():
            changed = True
            continue
        valid_cache[key] = entry
        try:
            if path.resolve().parent == TTS_TURBO_OUTPUT_DIR.resolve():
                cache_keys_by_filename.setdefault(path.name, []).append(key)
        except Exception:
            pass
    if valid_cache != tts_cache:
        app_state.tts_cache = valid_cache
        sync_shared_state_aliases()

    file_infos = []
    for item in TTS_TURBO_OUTPUT_DIR.glob("*.wav"):
        try:
            stat = item.stat()
        except Exception:
            continue
        file_infos.append(
            {
                "path": item,
                "name": item.name,
                "mtime": stat.st_mtime,
                "size": stat.st_size,
                "referenced": item.name in cache_keys_by_filename,
            }
        )

    file_infos.sort(key=lambda info: info["mtime"])
    total_bytes = sum(info["size"] for info in file_infos)
    removable: list[dict] = []
    for info in file_infos:
        if (now - info["mtime"]) > TTS_OUTPUT_TTL_SECONDS:
            removable.append(info)

    active_names = {info["name"] for info in removable}
    remaining = [info for info in file_infos if info["name"] not in active_names]
    remaining_bytes = total_bytes - sum(info["size"] for info in removable)
    while len(remaining) > TTS_OUTPUT_MAX_FILES or remaining_bytes > TTS_OUTPUT_MAX_BYTES:
        target = next((info for info in remaining if not info["referenced"]), remaining[0] if remaining else None)
        if target is None:
            break
        removable.append(target)
        remaining.remove(target)
        remaining_bytes -= target["size"]

    removed_files = 0
    for info in removable:
        try:
            info["path"].unlink(missing_ok=True)
            removed_files += 1
        except Exception:
            continue
        cache_keys = cache_keys_by_filename.get(info["name"], [])
        for cache_key in cache_keys:
            if cache_key in tts_cache:
                tts_cache.pop(cache_key, None)
                changed = True

    if removed_files:
        changed = True
    if changed:
        save_tts_cache()
    return {"ran": True, "removed_files": removed_files, **summarize_tts_storage()}


def maybe_schedule_tts_cleanup(force: bool = False) -> None:
    global tts_cleanup_task
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        cleanup_tts_storage(force=force)
        return
    if tts_cleanup_task and not tts_cleanup_task.done():
        return
    app_state.tts_cleanup_task = loop.create_task(asyncio.to_thread(cleanup_tts_storage, force))
    sync_shared_state_aliases()

def _resolve_cached_audio_path(entry: dict) -> Path | None:
    filename = entry.get("filename")
    if not filename:
        return None

    audio_url = (entry.get("audio_url") or "").strip()
    if audio_url.startswith("/tts_audio/") or entry.get("engine") == "turbo":
        return (TTS_TURBO_OUTPUT_DIR / filename).resolve()

    if audio_url.startswith("/audio/") or entry.get("engine") == "comfy_fallback":
        subfolder = (entry.get("subfolder") or "").strip().replace("/", os.sep).replace("\\", os.sep)
        return (COMFYUI_OUTPUT_DIR / subfolder / filename).resolve()

    return None


def get_cached_tts_entry(tts_text: str, voice_mode: str = "dialogue") -> dict | None:
    key = build_tts_cache_key(tts_text, voice_mode=voice_mode)
    entry = tts_cache.get(key)
    if not isinstance(entry, dict):
        return None

    target = _resolve_cached_audio_path(entry)
    if not target or not target.exists():
        tts_cache.pop(key, None)
        save_tts_cache()
        return None

    return {
        "cache_key": key,
        "engine": entry.get("engine"),
        "audio_url": entry.get("audio_url"),
        "filename": entry.get("filename"),
        "subfolder": entry.get("subfolder"),
        "tts_text": entry.get("tts_text") or tts_text,
        "voice_mode": entry.get("voice_mode") or voice_mode,
        "created_at": entry.get("created_at"),
    }


def store_tts_cache_entry(tts_text: str, voice_mode: str, *, engine: str, audio_url: str, filename: str, subfolder: str = "") -> dict:
    key = build_tts_cache_key(tts_text, voice_mode=voice_mode)
    entry = {
        "engine": engine,
        "audio_url": audio_url,
        "filename": filename,
        "subfolder": subfolder,
        "tts_text": tts_text,
        "voice_mode": voice_mode,
        "created_at": time.time(),
    }
    tts_cache[key] = entry
    save_tts_cache()
    maybe_schedule_tts_cleanup()
    return {"cache_key": key, **entry}


def update_session_message_meta(message_id: str | None, **meta_updates) -> dict | None:
    if not message_id:
        return None
    for session in sessions:
        for message in session.get("messages", []):
            if message.get("id") != message_id:
                continue
            meta = message.setdefault("meta", {})
            for key, value in meta_updates.items():
                if value is not None:
                    meta[key] = value
            session["updated_at"] = time.time()
            if session.get("id") == current_session_id:
                session["scene_memory"] = _copy_scene_memory()
                session["title"] = _session_title_from_messages(session.get("messages", []))
            save_sessions()
            return message
    return None


def build_tts_message_meta(*, tts_text: str, audio_url: str, filename: str, engine: str, voice_mode: str, subfolder: str = "") -> dict:
    return {
        "tts_text": tts_text,
        "audio_url": audio_url,
        "filename": filename,
        "engine": engine,
        "voice_mode": voice_mode,
        "subfolder": subfolder,
        "saved_at": time.time(),
    }


async def synthesize_tts_response(raw_text: str, *, voice_mode: str | None = None, dialogue_only: bool = True, message_id: str | None = None) -> dict:
    if not can_speak_message(raw_text):
        raise ValueError("No speakable text found for voice playback.")

    resolved_voice_mode = resolve_tts_voice_mode(voice_mode, dialogue_only=dialogue_only)
    tts_payload = build_tts_request_content(raw_text, resolved_voice_mode)
    tts_text = tts_payload["tts_text"]
    if not tts_text:
        raise ValueError("No speakable text found for voice playback.")

    cached = get_cached_tts_entry(tts_text, voice_mode=resolved_voice_mode)
    if cached:
        if message_id:
            update_session_message_meta(
                message_id,
                tts=build_tts_message_meta(
                    tts_text=cached.get("tts_text") or tts_text,
                    audio_url=cached.get("audio_url"),
                    filename=cached.get("filename"),
                    engine=cached.get("engine") or "turbo",
                    voice_mode=cached.get("voice_mode") or resolved_voice_mode,
                    subfolder=cached.get("subfolder") or "",
                ),
            )
        return {
            "audio_url": cached.get("audio_url"),
            "tts_text": cached.get("tts_text") or tts_text,
            "engine": cached.get("engine"),
            "voice_mode": cached.get("voice_mode") or resolved_voice_mode,
            "cached": True,
        }

    try:
        turbo_audio = await generate_turbo_tts_for_segments(tts_payload["segments"])
        filename = turbo_audio["filename"]
        proxy_url = f"/tts_audio/{quote(filename)}"
        store_tts_cache_entry(
            tts_text,
            resolved_voice_mode,
            engine="turbo",
            audio_url=proxy_url,
            filename=filename,
        )
        if message_id:
            update_session_message_meta(
                message_id,
                tts=build_tts_message_meta(
                    tts_text=tts_text,
                    audio_url=proxy_url,
                    filename=filename,
                    engine="turbo",
                    voice_mode=resolved_voice_mode,
                ),
            )
        return {
            "audio_url": proxy_url,
            "tts_text": tts_text,
            "engine": "turbo",
            "voice_mode": resolved_voice_mode,
            "cached": False,
        }
    except Exception as turbo_error:
        try:
            audio_info = await generate_comfy_tts(tts_text, client_id=f"tts-{uuid.uuid4()}")
            filename = audio_info["filename"]
            subfolder = audio_info.get("subfolder", "")
            proxy_url = f"/audio/{quote(filename)}"
            if subfolder:
                proxy_url += f"?subfolder={quote(subfolder)}"
            store_tts_cache_entry(
                tts_text,
                resolved_voice_mode,
                engine="comfy_fallback",
                audio_url=proxy_url,
                filename=filename,
                subfolder=subfolder,
            )
            if message_id:
                update_session_message_meta(
                    message_id,
                    tts=build_tts_message_meta(
                        tts_text=tts_text,
                        audio_url=proxy_url,
                        filename=filename,
                        engine="comfy_fallback",
                        voice_mode=resolved_voice_mode,
                        subfolder=subfolder,
                    ),
                )
            return {
                "audio_url": proxy_url,
                "tts_text": tts_text,
                "engine": "comfy_fallback",
                "voice_mode": resolved_voice_mode,
                "cached": False,
                "warning": f"Turbo worker failed: {turbo_error}",
            }
        except Exception as comfy_error:
            raise RuntimeError(f"Turbo TTS failed: {turbo_error}. Fallback failed: {comfy_error}") from comfy_error


async def generate_comfy_tts(tts_text: str, client_id: str):
    if httpx_client is None:
        raise RuntimeError("HTTP client is not initialized yet.")

    workflow = None
    for workflow_path in TTS_WORKFLOW_PATHS:
        if os.path.exists(workflow_path):
            with open(workflow_path, "r", encoding="utf-8") as f:
                workflow = json.load(f)
            break

    if workflow is None:
        raise FileNotFoundError("Chatterbox TTS workflow not found in workflow_api.")
    if not isinstance(workflow, dict):
        raise ValueError("Chatterbox TTS workflow must be an API JSON dict.")

    tts_node = workflow.get("1")
    save_node = workflow.get("2")
    if not tts_node or tts_node.get("class_type") != "ChatterboxTTS":
        raise ValueError("Chatterbox TTS workflow is missing node 1.")
    if not save_node or save_node.get("class_type") != "SaveAudio":
        raise ValueError("Chatterbox TTS workflow is missing node 2.")

    tts_inputs = tts_node.setdefault("inputs", {})
    tts_inputs["text"] = tts_text
    workflow_token_cap = int(tts_inputs.get("max_new_tokens", 600) or 600)
    tts_inputs["max_new_tokens"] = max(workflow_token_cap, estimate_tts_max_new_tokens(tts_text))
    tts_inputs["seed"] = random.randint(1, 999999999999999)

    save_inputs = save_node.setdefault("inputs", {})
    save_inputs["filename_prefix"] = "audio/keer_tts"

    async def submit_prompt():
        payload = {"prompt": workflow, "client_id": client_id}
        response = await httpx_client.post(f"{COMFYUI_URL}/prompt", json=payload, timeout=60.0)
        response.raise_for_status()
        data = response.json()
        if "prompt_id" not in data:
            raise ValueError(f"No prompt_id in response: {data}")
        return data["prompt_id"]

    prompt_id = await retry_with_backoff(submit_prompt, max_retries=2, initial_delay=1.0)

    max_wait = 300.0
    wait_time = 0.5
    elapsed = 0.0

    while elapsed < max_wait:
        hist_res = await httpx_client.get(f"{COMFYUI_URL}/history/{prompt_id}", timeout=10.0)
        hist_res.raise_for_status()
        hist_dict = hist_res.json()
        if prompt_id in hist_dict:
            outputs = hist_dict[prompt_id].get("outputs", {})
            for node_output in outputs.values():
                audio_items = node_output.get("audio", [])
                if audio_items:
                    return audio_items[0]
        await asyncio.sleep(wait_time)
        elapsed += wait_time
        wait_time = min(wait_time * 1.5, 2.0)

    raise TimeoutError("Voice generation finished without an audio output.")


def get_turbo_worker_env() -> dict:
    env = os.environ.copy()
    env["HF_HOME"] = TTS_TURBO_CACHE_DIR
    env["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
    env["TRANSFORMERS_CACHE"] = str(Path(TTS_TURBO_CACHE_DIR) / "transformers")
    env["TTS_TURBO_REFERENCE_AUDIO"] = TTS_TURBO_REFERENCE_AUDIO
    env["TTS_TURBO_NARRATION_REFERENCE_AUDIO"] = TTS_TURBO_REFERENCE_AUDIO
    env["TTS_TURBO_OUTPUT_DIR"] = str(TTS_TURBO_OUTPUT_DIR)
    env["TTS_TURBO_CACHE_DIR"] = TTS_TURBO_CACHE_DIR
    env["PYTHONUNBUFFERED"] = "1"
    return env


async def get_turbo_worker_health():
    if httpx_client is None:
        return None
    try:
        response = await httpx_client.get(f"{TTS_TURBO_WORKER_URL}/health", timeout=3.0)
        if response.status_code == 200:
            return response.json()
    except Exception:
        return None
    return None


async def ensure_turbo_worker_running():
    health = await get_turbo_worker_health()
    if health:
        return health

    if tts_worker_start_lock is None:
        raise RuntimeError("Turbo worker lock is not initialized.")

    async with tts_worker_start_lock:
        health = await get_turbo_worker_health()
        if health:
            return health

        TTS_TURBO_LOG_DIR.mkdir(parents=True, exist_ok=True)
        TTS_TURBO_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        stdout_path = TTS_TURBO_LOG_DIR / "tts_turbo_worker.out.log"
        stderr_path = TTS_TURBO_LOG_DIR / "tts_turbo_worker.err.log"

        with open(stdout_path, "a", encoding="utf-8") as stdout_handle, open(stderr_path, "a", encoding="utf-8") as stderr_handle:
            subprocess.Popen(
                [
                    TTS_TURBO_PYTHON,
                    "-m",
                    "uvicorn",
                    "tts_turbo_worker:app",
                    "--host",
                    TTS_TURBO_WORKER_HOST,
                    "--port",
                    str(TTS_TURBO_WORKER_PORT),
                ],
                cwd=str(APP_DIR),
                env=get_turbo_worker_env(),
                stdout=stdout_handle,
                stderr=stderr_handle,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

        for _ in range(50):
            await asyncio.sleep(0.5)
            health = await get_turbo_worker_health()
            if health:
                return health

    raise RuntimeError("Turbo TTS worker did not start in time.")


def get_turbo_reference_audio(role: str = "dialogue") -> str:
    return TTS_TURBO_REFERENCE_AUDIO


def combine_turbo_wav_files(segment_outputs: list[dict], output_path: Path) -> dict:
    if not segment_outputs:
        raise ValueError("No audio segments were generated.")

    base_format = None
    gap_bytes = b""
    combined_frames: list[bytes] = []
    total_generate_seconds = 0.0

    for index, segment in enumerate(segment_outputs):
        path = Path(segment["path"])
        with wave.open(str(path), "rb") as wav_file:
            format_info = (
                wav_file.getnchannels(),
                wav_file.getsampwidth(),
                wav_file.getframerate(),
                wav_file.getcomptype(),
                wav_file.getcompname(),
            )
            frames = wav_file.readframes(wav_file.getnframes())

        if base_format is None:
            base_format = format_info
            gap_frame_count = int(format_info[2] * (TTS_TURBO_SEGMENT_GAP_MS / 1000.0))
            gap_bytes = b"\x00" * gap_frame_count * format_info[0] * format_info[1]
        elif format_info != base_format:
            raise ValueError("Turbo TTS returned incompatible WAV segment formats.")

        if index > 0 and gap_bytes:
            combined_frames.append(gap_bytes)
        combined_frames.append(frames)
        total_generate_seconds += float(segment.get("generate_seconds") or 0.0)

    with wave.open(str(output_path), "wb") as wav_file:
        wav_file.setnchannels(base_format[0])
        wav_file.setsampwidth(base_format[1])
        wav_file.setframerate(base_format[2])
        wav_file.writeframes(b"".join(combined_frames))

    return {
        "filename": output_path.name,
        "sample_rate": base_format[2],
        "generate_seconds": round(total_generate_seconds, 2),
        "bytes": output_path.stat().st_size,
    }


async def generate_turbo_tts(tts_text: str, audio_prompt_path: str | None = None):
    await ensure_turbo_worker_running()
    payload = {"text": tts_text}
    if audio_prompt_path:
        payload["audio_prompt_path"] = audio_prompt_path
    response = await httpx_client.post(f"{TTS_TURBO_WORKER_URL}/synthesize", json=payload, timeout=900.0)
    response.raise_for_status()
    data = response.json()
    filename = data.get("filename")
    if not filename:
        raise ValueError(f"Turbo worker returned invalid response: {data}")
    return data


async def generate_turbo_tts_for_segments(segments: list[dict[str, str]]):
    if not segments:
        raise ValueError("No speakable text found for voice playback.")

    if len(segments) == 1:
        segment = segments[0]
        return await generate_turbo_tts(segment["text"], audio_prompt_path=get_turbo_reference_audio(segment.get("role", "dialogue")))

    generated_segments: list[dict] = []
    temp_paths: list[Path] = []
    try:
        for segment in segments:
            segment_audio = await generate_turbo_tts(
                segment["text"],
                audio_prompt_path=get_turbo_reference_audio(segment.get("role", "dialogue")),
            )
            audio_path = (TTS_TURBO_OUTPUT_DIR / segment_audio["filename"]).resolve()
            if not audio_path.exists():
                raise FileNotFoundError(f"Turbo TTS output missing: {audio_path.name}")
            generated_segments.append({"path": audio_path, "generate_seconds": segment_audio.get("generate_seconds")})
            temp_paths.append(audio_path)

        combined_path = TTS_TURBO_OUTPUT_DIR / f"keer_turbo_mix_{uuid.uuid4().hex[:12]}.wav"
        return combine_turbo_wav_files(generated_segments, combined_path)
    finally:
        for temp_path in temp_paths:
            try:
                if temp_path.exists():
                    temp_path.unlink()
            except OSError:
                pass


async def warmup_turbo_worker():
    await ensure_turbo_worker_running()
    response = await httpx_client.post(f"{TTS_TURBO_WORKER_URL}/warmup", timeout=900.0)
    response.raise_for_status()
    return response.json()


def set_tts_job_state(job_id: str, status: str, **updates):
    job = tts_jobs.get(job_id)
    if not job:
        return None
    job["status"] = status
    job["updated_at"] = time.time()
    for key, value in updates.items():
        if value is not None:
            job[key] = value
    prune_tts_jobs(keep_job_ids={job_id})
    return job


def prune_tts_jobs(*, keep_job_ids: set[str] | None = None) -> None:
    keep_job_ids = {job_id for job_id in (keep_job_ids or set()) if job_id}
    now = time.time()
    terminal_jobs = sorted(
        (
            job for job in tts_jobs.values()
            if isinstance(job, dict) and job.get("status") in TTS_JOB_TERMINAL_STATUSES
        ),
        key=lambda job: job.get("updated_at", job.get("created_at", 0)),
        reverse=True,
    )

    fresh_recent_ids = {
        job["job_id"]
        for job in terminal_jobs[:TTS_JOB_MAX_RECENT]
        if (now - float(job.get("updated_at", job.get("created_at", now)) or now)) <= TTS_JOB_TTL_SECONDS
    }

    removable_ids = []
    for job_id, job in tts_jobs.items():
        if job_id in keep_job_ids:
            continue
        if not isinstance(job, dict):
            removable_ids.append(job_id)
            continue
        status = job.get("status")
        if status not in TTS_JOB_TERMINAL_STATUSES:
            continue

        last_updated = float(job.get("updated_at", job.get("created_at", now)) or now)
        is_fresh = (now - last_updated) <= TTS_JOB_TTL_SECONDS
        if is_fresh and job_id in fresh_recent_ids:
            continue
        removable_ids.append(job_id)

    for job_id in removable_ids:
        tts_jobs.pop(job_id, None)


async def background_warmup_turbo_worker():
    try:
        await warmup_turbo_worker()
        print("Turbo TTS worker warmed up.", file=sys.stderr, flush=True)
    except Exception as exc:
        print(f"Turbo TTS warmup skipped: {exc}", file=sys.stderr, flush=True)


async def run_tts_job(job_id: str, raw_text: str, dialogue_only: bool, voice_mode: str | None = None, message_id: str | None = None):
    try:
        if not can_speak_message(raw_text):
            raise ValueError("No speakable text found for voice playback.")

        resolved_voice_mode = resolve_tts_voice_mode(voice_mode, dialogue_only=dialogue_only)
        tts_payload = build_tts_request_content(raw_text, resolved_voice_mode)
        tts_text = tts_payload["tts_text"]
        if not tts_text:
            raise ValueError("No speakable text found for voice playback.")

        set_tts_job_state(job_id, "queued", tts_text=tts_text, voice_mode=resolved_voice_mode, message="Queued")

        cached = get_cached_tts_entry(tts_text, voice_mode=resolved_voice_mode)
        if cached:
            set_tts_job_state(
                job_id,
                "ready",
                engine=cached.get("engine"),
                audio_url=cached.get("audio_url"),
                filename=cached.get("filename"),
                tts_text=cached.get("tts_text") or tts_text,
                voice_mode=cached.get("voice_mode") or resolved_voice_mode,
                message="Ready (cached)",
            )
            if message_id:
                update_session_message_meta(
                    message_id,
                    tts=build_tts_message_meta(
                        tts_text=cached.get("tts_text") or tts_text,
                        audio_url=cached.get("audio_url"),
                        filename=cached.get("filename"),
                        engine=cached.get("engine") or "turbo",
                        voice_mode=cached.get("voice_mode") or resolved_voice_mode,
                        subfolder=cached.get("subfolder") or "",
                    ),
                )
            return

        health = await get_turbo_worker_health()
        if not health:
            set_tts_job_state(job_id, "loading", engine="turbo", message="Starting voice worker")
        elif not health.get("model_loaded"):
            set_tts_job_state(job_id, "loading", engine="turbo", message="Loading voice model")
        else:
            set_tts_job_state(job_id, "generating", engine="turbo", message="Generating audio")

        await warmup_turbo_worker()
        set_tts_job_state(job_id, "generating", engine="turbo", message="Generating audio")
        turbo_audio = await generate_turbo_tts_for_segments(tts_payload["segments"])
        proxy_url = f"/tts_audio/{quote(turbo_audio['filename'])}"
        set_tts_job_state(
            job_id,
            "ready",
            engine="turbo",
            audio_url=proxy_url,
            filename=turbo_audio["filename"],
            duration_seconds=turbo_audio.get("generate_seconds"),
            voice_mode=resolved_voice_mode,
            message="Ready",
        )
        store_tts_cache_entry(
            tts_text,
            resolved_voice_mode,
            engine="turbo",
            audio_url=proxy_url,
            filename=turbo_audio["filename"],
        )
        if message_id:
            update_session_message_meta(
                message_id,
                tts=build_tts_message_meta(
                    tts_text=tts_text,
                    audio_url=proxy_url,
                    filename=turbo_audio["filename"],
                    engine="turbo",
                    voice_mode=resolved_voice_mode,
                ),
            )
        return
    except Exception as turbo_error:
        set_tts_job_state(job_id, "fallback", engine="comfy_fallback", message="Turbo failed, trying fallback")
        try:
            resolved_voice_mode = resolve_tts_voice_mode(voice_mode, dialogue_only=dialogue_only)
            tts_text = tts_jobs[job_id].get("tts_text") or build_tts_request_content(raw_text, resolved_voice_mode).get("tts_text", "")
            audio_info = await generate_comfy_tts(tts_text, client_id=f"tts-{uuid.uuid4()}")
            filename = audio_info["filename"]
            subfolder = audio_info.get("subfolder", "")
            proxy_url = f"/audio/{quote(filename)}"
            if subfolder:
                proxy_url += f"?subfolder={quote(subfolder)}"
            set_tts_job_state(
                job_id,
                "ready",
                engine="comfy_fallback",
                audio_url=proxy_url,
                filename=filename,
                warning=f"Turbo worker failed: {turbo_error}",
                voice_mode=resolved_voice_mode,
                message="Ready",
            )
            store_tts_cache_entry(
                tts_text,
                resolved_voice_mode,
                engine="comfy_fallback",
                audio_url=proxy_url,
                filename=filename,
                subfolder=subfolder,
            )
            if message_id:
                update_session_message_meta(
                    message_id,
                    tts=build_tts_message_meta(
                        tts_text=tts_text,
                        audio_url=proxy_url,
                        filename=filename,
                        engine="comfy_fallback",
                        voice_mode=resolved_voice_mode,
                        subfolder=subfolder,
                    ),
                )
        except Exception as comfy_error:
            set_tts_job_state(
                job_id,
                "error",
                engine="turbo",
                error=f"Turbo TTS failed: {turbo_error}. Fallback failed: {comfy_error}",
                message="Error",
            )


def save_scene_memory():
    """Save scene memory for continuity across sessions"""
    sessions_manager.save_scene_memory(
        scene_memory_file,
        scene_memory,
        persist_current_session_fn=persist_current_session,
        aiofiles_module=aiofiles,
        async_save_scene_memory_fn=_async_save_scene_memory,
    )

async def _async_save_scene_memory():
    """Async version of scene memory save"""
    await sessions_manager.async_save_scene_memory(scene_memory_file, scene_memory)


def save_sessions():
    sessions_manager.save_sessions(sessions_file)


def save_chat_history() -> None:
    sessions_manager.save_chat_history(history_file)


async def save_chat_history_async() -> None:
    await sessions_manager.save_chat_history_async(history_file)


def _copy_scene_memory():
    return sessions_manager.copy_scene_memory(scene_memory)


def _session_title_from_messages(messages: list) -> str:
    return sessions_manager.session_title_from_messages(messages)


def get_session_by_id(session_id: str):
    return sessions_manager.get_session_by_id(session_id)


def ensure_session():
    session = sessions_manager.ensure_session(_default_scene_memory, save_sessions)
    sync_shared_state_aliases()
    return session


def sync_globals_from_session(session: dict):
    sessions_manager.sync_globals_from_session(
        session,
        merge_scene_memory_fn=merge_scene_memory,
        mark_memory_dirty_fn=mark_memory_dirty,
        history_limit=20,
    )
    sync_shared_state_aliases()


def persist_current_session():
    sessions_manager.persist_current_session(
        ensure_session_fn=ensure_session,
        save_sessions_fn=save_sessions,
    )


def append_session_message(role: str, content: str = "", image_url: str | None = None, meta: dict | None = None):
    return sessions_manager.append_session_message(
        role,
        content=content,
        image_url=image_url,
        meta=meta,
        ensure_session_fn=ensure_session,
        persist_current_session_fn=persist_current_session,
        mark_memory_dirty_fn=mark_memory_dirty,
    )


def load_sessions():
    sessions_manager.load_sessions(
        sessions_file,
        ensure_session_fn=ensure_session,
        sync_globals_from_session_fn=sync_globals_from_session,
    )
    sync_shared_state_aliases()

# =============================================================================
# CHARACTER + WARDROBE INFERENCE
# =============================================================================
_EXTRACT_CHARS_QUOTED_RE = re.compile(r"['\"]([A-Z][a-z]+)['\"]")
_EXTRACT_CHARS_SENT_RE = re.compile(r'[.!?]')


def extract_characters_from_history(messages: list) -> list:
    """Extract mentioned character names/entities from recent messages."""
    names: set[str] = set()
    for msg in messages[-5:]:
        text = msg.get("content", "")
        names.update(_EXTRACT_CHARS_QUOTED_RE.findall(text))
        for sent in _EXTRACT_CHARS_SENT_RE.split(text):
            words = sent.strip().split()
            if words and words[0][0].isupper() and words[0].isalpha():
                names.add(words[0])
    return list(names)[:3]


def _clean_wardrobe_phrase(color: str | None, item: str) -> str:
    pieces = []
    if color:
        pieces.append(color.strip().lower())
    pieces.append(item.strip().lower())
    return " ".join(pieces)


def _clean_wardrobe_match(match: re.Match[str]) -> str:
    groups = match.groupdict()
    item = (groups.get("item") or match.group(1)).strip().lower()
    color = (groups.get("color") or "").strip().lower() or None
    allowed_fillers = {
        "light", "dark", "bright", "pale", "deep", "hot", "neon",
        "lace", "lacy", "silk", "silky", "satin", "lightweight", "mesh", "net", "fishnet",
        "beach", "bath", "bathroom",
    }
    if "item" in groups:
        item_start = match.start("item")
        if color and "color" in groups:
            between = match.string[match.end("color"):item_start].lower()
            filler_tokens = [token for token in re.findall(r"[a-z]+", between) if token not in allowed_fillers]
            if "and" in filler_tokens or len(filler_tokens) > 1:
                color = None
        if not color:
            prefix_window = match.string[max(0, item_start - 32):item_start].lower()
            color_matches = list(re.finditer(r"\b(white|black|blue|red|pink|green|yellow|orange|purple|brown|beige|tan|gray|grey|cream)\b", prefix_window))
            if color_matches:
                last_color = color_matches[-1]
                candidate = last_color.group(1)
                between = prefix_window[last_color.end():]
                filler_tokens = [token for token in re.findall(r"[a-z]+", between) if token not in allowed_fillers]
                if "and" not in filler_tokens and len(filler_tokens) <= 1:
                    color = candidate
    return _clean_wardrobe_phrase(color, item)


def _outfit_is(value: str | None, *suffixes: str) -> bool:
    if not isinstance(value, str):
        return False
    normalized = " ".join(value.strip().lower().split())
    return any(normalized == suffix or normalized.endswith(f" {suffix}") for suffix in suffixes)


def _set_swimwear_components(wardrobe: dict, outfit: str) -> None:
    normalized = " ".join((outfit or "").strip().lower().split())
    color = normalized.rsplit(" ", 1)[0] if " " in normalized else ""
    if normalized.endswith(" bikini"):
        prefix = f"{color} " if color else ""
        wardrobe["top"] = f"{prefix}bikini top".strip()
        wardrobe["bottom"] = f"{prefix}bikini bottom".strip()
    elif normalized.endswith(" swimsuit"):
        wardrobe["top"] = None
        wardrobe["bottom"] = None


def _build_priority_wardrobe_terms(wardrobe: dict) -> list[str]:
    visual_state = ensure_visual_state_shape(scene_memory.get("visual_state"))
    if visual_state.get("body_state") == "covered" or wardrobe.get("covered") or wardrobe.get("full_outfit") == "covered outfit":
        terms = ["covered outfit", "completely covered"]
        if wardrobe.get("wetness"):
            terms.append(str(wardrobe["wetness"]))
        return terms

    terms: list[str] = []
    base_outfit = visual_state.get("base_outfit") or wardrobe.get("full_outfit")
    overlay = visual_state.get("overlay") or wardrobe.get("outerwear")
    if base_outfit:
        terms.append(str(base_outfit))
    if overlay:
        terms.append(str(overlay))
    if visual_state.get("body_state") == "covered_top" or wardrobe.get("covered_top"):
        terms.append("covered_top")
    if visual_state.get("body_state") == "covered_bottom" or wardrobe.get("covered_bottom"):
        terms.append("covered_bottom")
    for key in ["top", "bottom", "footwear", "wetness", "style"]:
        value = wardrobe.get(key)
        if value:
            terms.append(str(value))
    return terms


def _apply_wardrobe_priority_to_prompt(prompt_body: str) -> str:
    wardrobe = scene_memory.get("wardrobe", {})
    prompt = normalize_image_prompt_text(prompt_body)
    if not prompt:
        return prompt

    if wardrobe.get("covered") or wardrobe.get("full_outfit") == "covered outfit":
        # Remove stale clothing tokens when the current state is covered so the
        # final Comfy prompt doesn't mix "bikini" and "covered outfit".
        clothing_patterns = [
            r"\b(?:white|black|blue|red|pink|green|yellow|orange|purple|brown|beige|tan|gray|grey|cream)\s+"
            r"(?:bikini|swimsuit|swimwear|beachwear|dress|eveningwear|bodysuit|teddy|top|fitted top|shorts|shorts|jeans|shorts|skirt|pants|leggings|trousers|shirt|top|blouse|hoodie|sweater|jacket|camisole|corset|tube top|slip dress|slip|bathrobe|robe|towel|cover-up|sarong)\b",
            r"\b(?:bikini(?: top| bottom)?|swimsuit|swimwear|beachwear|dress|eveningwear|bodysuit|teddy|top|fitted top|shorts|shorts|jeans|shorts|skirt|pants|leggings|trousers|shirt|top|blouse|hoodie|sweater|jacket|camisole|corset|tube top|slip dress|slip|bathrobe|robe|towel|cover-up|sarong)\b",
            r"\b(?:covered_top|covered_bottom)\b",
            r"\bin a\b",
        ]
        for pattern in clothing_patterns:
            prompt = re.sub(pattern, "", prompt, flags=re.IGNORECASE)
        prompt = normalize_image_prompt_text(prompt)

    priority_terms = _build_priority_wardrobe_terms(wardrobe)
    if priority_terms:
        prefix = ", ".join(priority_terms)
        if prefix:
            prompt = f"{prefix}, {prompt}" if prompt else prefix

    prompt = normalize_image_prompt_text(prompt)
    parts = [part.strip() for part in prompt.split(",") if part.strip()]
    seen: set[str] = set()
    deduped_parts: list[str] = []
    for part in parts:
        key = part.lower()
        if key in seen:
            continue
        seen.add(key)
        deduped_parts.append(part)
    return ", ".join(deduped_parts)


def _wardrobe_has_Restricted_state(wardrobe: dict) -> bool:
    for key in ["full_outfit", "top", "bottom", "outerwear", "footwear", "wetness", "style"]:
        if wardrobe.get(key):
            return True
    return bool(wardrobe.get("covered_top") or wardrobe.get("covered_bottom") or wardrobe.get("covered"))


def _sync_wardrobe_exposure_flags(wardrobe: dict) -> None:
    if wardrobe.get("full_outfit") == "covered outfit":
        wardrobe["covered_top"] = True
        wardrobe["covered_bottom"] = True
        wardrobe["covered"] = True
        return

    if wardrobe.get("outerwear") and any(token in str(wardrobe["outerwear"]).lower() for token in ("towel", "robe", "coat", "cover-up", "cover up", "sarong")):
        wardrobe["covered_top"] = False
        wardrobe["covered_bottom"] = False
        wardrobe["covered"] = False

    if wardrobe.get("top"):
        wardrobe["covered_top"] = False
    if wardrobe.get("bottom"):
        wardrobe["covered_bottom"] = False

    wardrobe["covered_top"] = bool(wardrobe.get("covered_top"))
    wardrobe["covered_bottom"] = bool(wardrobe.get("covered_bottom"))
    wardrobe["covered"] = bool(wardrobe.get("covered_top") and wardrobe.get("covered_bottom"))


def ensure_visual_state_shape(value: dict | None = None) -> dict:
    state = {
        "body_state": "covered",
        "base_outfit": None,
        "overlay": None,
        "wetness": None,
        "style": None,
        "last_non_covered_outfit": None,
        "visual_revision": 0,
        "last_change_source": None,
        "change_log": [],
    }
    if not isinstance(value, dict):
        return state
    state.update({k: v for k, v in value.items() if k in state and k != "change_log"})
    if isinstance(value.get("change_log"), list):
        state["change_log"] = list(value["change_log"])[-12:]
    return state


def _build_visual_signature(wardrobe: dict) -> dict[str, object]:
    if wardrobe.get("covered") or wardrobe.get("full_outfit") == "covered outfit":
        body_state = "covered"
    elif wardrobe.get("covered_top") and wardrobe.get("covered_bottom"):
        body_state = "covered"
    elif wardrobe.get("covered_top"):
        body_state = "covered_top"
    elif wardrobe.get("covered_bottom"):
        body_state = "covered_bottom"
    else:
        body_state = "covered"

    if body_state == "covered":
        base_outfit = None
    elif wardrobe.get("full_outfit") and wardrobe.get("full_outfit") != "covered outfit":
        base_outfit = str(wardrobe["full_outfit"])
    else:
        top = wardrobe.get("top")
        bottom = wardrobe.get("bottom")
        if top and bottom:
            base_outfit = f"{top} + {bottom}"
        else:
            base_outfit = top or bottom

    overlay = wardrobe.get("outerwear") or None
    return {
        "body_state": body_state,
        "base_outfit": base_outfit,
        "overlay": overlay,
        "wetness": wardrobe.get("wetness"),
        "style": wardrobe.get("style"),
    }


def _append_visual_change_log(visual_state: dict, summary: dict[str, object], source: str) -> None:
    entry = {
        "revision": int(visual_state.get("visual_revision") or 0),
        "body_state": summary.get("body_state"),
        "base_outfit": summary.get("base_outfit"),
        "overlay": summary.get("overlay"),
        "wetness": summary.get("wetness"),
        "style": summary.get("style"),
        "setting": scene_memory.get("current_setting"),
        "source": source,
        "timestamp": time.time(),
    }
    log = list(visual_state.get("change_log") or [])
    log.append(entry)
    visual_state["change_log"] = log[-12:]


def resolve_visual_conflicts(source: str = "system") -> dict:
    wardrobe = scene_memory.setdefault("wardrobe", {})
    _sync_wardrobe_exposure_flags(wardrobe)

    if wardrobe.get("covered") or wardrobe.get("full_outfit") == "covered outfit":
        wardrobe["full_outfit"] = "covered outfit"
        wardrobe["top"] = None
        wardrobe["bottom"] = None
        wardrobe["outerwear"] = None
        wardrobe["covered_top"] = True
        wardrobe["covered_bottom"] = True
        wardrobe["covered"] = True
    elif wardrobe.get("outerwear") and any(token in str(wardrobe["outerwear"]).lower() for token in ("towel", "robe", "coat", "cover-up", "cover up", "sarong")):
        wardrobe["covered"] = False
        wardrobe["covered_top"] = False
        wardrobe["covered_bottom"] = False
        if wardrobe.get("full_outfit") == "covered outfit":
            wardrobe["full_outfit"] = None

    visual_state = ensure_visual_state_shape(scene_memory.get("visual_state"))
    previous_signature = {
        "body_state": visual_state.get("body_state"),
        "base_outfit": visual_state.get("base_outfit"),
        "overlay": visual_state.get("overlay"),
        "wetness": visual_state.get("wetness"),
        "style": visual_state.get("style"),
    }
    summary = _build_visual_signature(wardrobe)
    if summary["body_state"] != "covered" and summary.get("base_outfit"):
        visual_state["last_non_covered_outfit"] = summary["base_outfit"]

    changed = any(previous_signature.get(key) != summary.get(key) for key in summary)
    if changed:
        visual_state["visual_revision"] = int(visual_state.get("visual_revision") or 0) + 1
        visual_state["last_change_source"] = source
        _append_visual_change_log(visual_state, summary, source)
    elif not visual_state.get("last_change_source"):
        visual_state["last_change_source"] = source

    visual_state["body_state"] = str(summary["body_state"])
    visual_state["base_outfit"] = summary.get("base_outfit")
    visual_state["overlay"] = summary.get("overlay")
    visual_state["wetness"] = summary.get("wetness")
    visual_state["style"] = summary.get("style")
    scene_memory["visual_state"] = visual_state
    return visual_state


def build_visual_debug_summary() -> dict:
    visual_state = resolve_visual_conflicts(source="debug")
    wardrobe = scene_memory.get("wardrobe", {})
    image_state = scene_memory.get("image_state", {})
    return {
        "setting": scene_memory.get("current_setting"),
        "wardrobe": dict(wardrobe),
        "visual_state": dict(visual_state),
        "image_state": dict(image_state),
        "wardrobe_summary": build_wardrobe_summary(),
        "visual_state_summary": build_visual_state_summary(),
        "compact_scene_state": build_compact_scene_state(),
    }


def build_visual_debug_payload(message_hint: str = "") -> dict:
    summary = build_visual_debug_summary()
    clean_hint = (message_hint or "").strip()
    image_hint = clean_hint or "image"
    chat_hint = clean_hint or "continue"
    image_context = build_filtered_image_context(chat_history[:-1], limit=4)
    chat_context = "\n".join([f"{msg['role'].title()}: {msg['content']}" for msg in chat_history[-3:]]) if chat_history else ""
    return {
        **summary,
        "chat_context_preview": chat_context,
        "image_context_preview": image_context,
        "chat_wardrobe_priority": build_chat_wardrobe_priority_instruction(chat_hint),
        "image_wardrobe_priority": build_wardrobe_continuity_instruction(image_hint),
        "image_prompt_preview": build_image_prompt_fallback(image_hint),
        "last_image_prompt": scene_memory.get("last_image_prompt"),
        "visual_timeline": list(reversed((summary["visual_state"].get("change_log") or [])[-5:])),
    }


def update_notable_visual_details_from_text(text: str) -> None:
    details = list(scene_memory.get("notable_details") or [])
    found: list[str] = []
    for regex in OUTFIT_DETAIL_REGEXES:
        for match in regex.finditer(text or ""):
            detail = " ".join(match.group(1).strip().split()).lower()
            if detail:
                found.append(detail)
    lowered = (text or "").lower()
    visual_phrase_checks = [
        ("mud on body", ("mud on her body", "mud on my body", "muddy body", "mud-caked", "covered in mud")),
        ("mud marks on skin", ("mud marks", "mud streaks", "mud-streaked", "mud splatters", "mud splattered")),
        ("dirty torn ripped robe", ("dirty torn robe", "torn robe", "toren robe", "ripped robe", "robe is dirty", "robe is torn", "robe is toren", "robe is ripped", "tattered robe")),
        ("unclean from the market", ("unclean", "dirty from the market", "market grime", "city grime")),
        ("iron chains", ("iron chains", "in chains", "chained", "shackles", "shackled")),
        ("ancient Rome, Spartacus-era setting", ("spartacus", "spartakas", "ancient rome", "rome")),
        ("looking back over shoulder", ("looking back over her shoulder", "looking back over my shoulder", "over her shoulder", "over my shoulder")),
        ("slow-motion runway stroll", ("slow-motion runway", "runway stroll", "languid pivot", "mid-stride", "hips rolling")),
        ("semi-lightweight bodice", ("semi-lightweight bodice", "bodice is semi-lightweight", "semi lightweight bodice")),
        ("lightweight skirt fabric", ("lightweight skirt", "practically lightweight", "practically see through", "see through skirt", "lightweight quality")),
        ("tiny ankle ribbons", ("tiny ribbons on my ankles", "tiny ribbons on her ankles", "ribbons on my ankles", "ribbons on her ankles", "ankle ribbons")),
        ("one leg lifted in stride", ("lifts one leg", "one leg slightly higher", "leg slightly higher", "one knee slightly bent")),
        ("long hair brushing lace shoulder", ("long hair brushes", "hair brushes against the lace", "hair brushes against her shoulder", "hair brushes against my shoulder")),
        ("one chest exposed, other chest covered", ("one chest out", "one chest out", "one chest exposed", "one chest exposed", "keep the other chest inside", "keep the other chest inside")),
        ("right chest exposed", ("right side lifts", "right side lifted", "visible chest", "visible chest", "exposed peak", "exposing the full curve")),
        ("left chest covered under lace", ("other one", "other chest", "left side", "barely covering", "tucked in", "keeping the other tucked")),
        ("lightweight pink fabric framing exposed chest", ("lightweight pink fabric frame", "lightweight pink fabric frames", "lace frame", "lace frames", "fabric frame", "fabric frames")),
        ("exposed cup edge", ("exposed cup", "edge of the exposed cup")),
        ("hands pressing chest", ("press them", "press inward", "pressing inward", "cupping the weight", "firm cradle of her palm")),
        ("lightweight fabric stretched taut", ("fabric stretches taut", "lightweight fabric stretches", "stretches taut", "clear undeniable swell")),
    ]
    for detail, phrases in visual_phrase_checks:
        if any(phrase in lowered for phrase in phrases):
            found.append(detail)
    if "skirt" in lowered and "see" in lowered and "through" in lowered:
        found.append("lightweight skirt fabric")
    if "ribbon" in lowered and "ankle" in lowered:
        found.append("tiny ankle ribbons")
    if ("one chest" in lowered or "one chest" in lowered) and any(token in lowered for token in ("other", "keep", "inside", "covered", "tucked")):
        found.append("one chest exposed, other chest covered")
    if any(token in lowered for token in ("visible chest", "exposed chest", "visible chest", "exposed chest")) and any(token in lowered for token in ("other one", "other chest", "left side", "right side")):
        found.append("one chest exposed, other chest covered")
    if any(token in lowered for token in ("visible chest", "beneath her chest", "exposed chest")):
        found.append("visible chest on exposed chest")
    if "right side" in lowered and any(token in lowered for token in ("lift", "lifts", "lifted", "exposing", "exposed")):
        found.append("right side of dress lifted")
    if "left side" in lowered and any(token in lowered for token in ("settle", "covered", "covering", "tucked")):
        found.append("left side of dress covering chest")
    if "lightweight pink" in lowered and any(token in lowered for token in ("fabric", "lace", "dress")):
        found.append("lightweight pink fabric")
    if any(token in lowered for token in ("press inward", "press them", "pressing inward", "squeeze")):
        found.append("hands pressing chest")
    if "fabric" in lowered and "taut" in lowered:
        found.append("lightweight fabric stretched taut")
    if not found:
        return
    for detail in found:
        if detail not in details:
            details.append(detail)
    scene_memory["notable_details"] = details[-20:]


def extract_specific_outfit_phrase(text: str, outfit: str) -> str | None:
    lowered_outfit = (outfit or "").strip().lower()
    if lowered_outfit in {"dress", "slip dress", "gown", "nightgown"}:
        match = SPECIFIC_DRESS_REGEX.search(text or "")
        if match:
            return " ".join(match.group(1).strip().split()).lower()
    if lowered_outfit in {"eveningwear", "dress", "slip", "robe"} or lowered_outfit.endswith((" eveningwear", " dress", " slip", " robe")):
        for regex in OUTFIT_DETAIL_REGEXES:
            match = regex.search(text or "")
            if match and any(token in match.group(1).lower() for token in ("eveningwear", "slip", "robe", "dress")):
                return " ".join(match.group(1).strip().split()).lower()
    return None


def build_notable_visual_details_summary(limit: int = 3) -> str:
    details = [str(item).strip() for item in (scene_memory.get("notable_details") or []) if str(item).strip()]
    if not details:
        return ""
    return ", ".join(details[-limit:])


def build_image_relevant_visual_details(limit: int = 12) -> list[str]:
    details = [str(item).strip() for item in (scene_memory.get("notable_details") or []) if str(item).strip()]
    if not details:
        return []

    wardrobe = scene_memory.get("wardrobe", {})
    visual_state = ensure_visual_state_shape(scene_memory.get("visual_state"))
    has_robe = any(
        "robe" in str(value).lower()
        for value in [wardrobe.get("outerwear"), wardrobe.get("full_outfit"), visual_state.get("overlay"), visual_state.get("base_outfit")]
        if value
    )
    body_is_covered = visual_state.get("body_state") == "covered" or wardrobe.get("covered") or wardrobe.get("full_outfit") == "covered outfit"

    filtered: list[str] = []
    for detail in details:
        lowered = detail.lower()
        if body_is_covered and any(token in lowered for token in ("robe", "linen")):
            continue
        if not has_robe and any(token in lowered for token in ("robe", "linen")):
            continue
        if body_is_covered and any(token in lowered for token in ("dress", "eveningwear", "top", "skirt", "dress", "lace", "covered", "fabric")):
            continue
        filtered.append(detail)
    return filtered[-limit:]


def text_requests_outerwear_removal(text: str) -> bool:
    lowered = (text or "").lower()
    if not re.search(r"\b(?:robe|rob|bathrobe|towel|cover-up|cover up|sarong|outerwear|cloth|fabric|it)\b", lowered):
        return False
    return bool(re.search(
        r"\b(?:remove|gremove|take\s+off|pull\s+off|pull\s+down|drop|drops|dropped|fall|falls|fell|let\s+.*fall|"
        r"slip\s+out|slips\s+out|strip|strips|throw\s+off|throws\s+off|over\s+her\s+head|over\s+my\s+head|"
        r"pool(?:s|ed)?\s+around|heap\s+around)\b",
        lowered,
    ))


def text_requests_full_covered_state(text: str) -> bool:
    lowered = (text or "").lower()
    if any(phrase in lowered for phrase in [
        "get covered", "get completely covered", "get covered", "get completely covered",
        "completely covered", "completely covered", "fully covered", "fully covered",
        "entirely bare", "utterly bare", "covered look", "covered outfit",
    ]):
        return True
    if text_requests_outerwear_removal(text) and not any(token in lowered for token in [
        "wearing underneath", "under the robe", "underneath the robe", "keep your", "another robe",
    ]):
        return True
    return False


def text_requests_back_view(text: str) -> bool:
    lowered = (text or "").lower()
    return bool(re.search(r"\b(?:turn|tun|turned|turning)\s+around\b", lowered)) or any(phrase in lowered for phrase in [
        "from behind", "back view", "show your back", "presenting her back", "presenting him his back",
        "view of her back", "view of his back", "her back", "his back",
    ])


def image_prompt_is_usable(text: str) -> tuple[bool, str]:
    cleaned = normalize_image_prompt_text(text)
    if not cleaned:
        return False, "empty"
    if IMAGE_PROMPT_PLACEHOLDER_REGEX.search(cleaned):
        return False, "placeholder_template"
    if cleaned.count("[") or cleaned.count("]"):
        return False, "unbalanced_markup"
    if len(re.findall(r"[a-zA-Z]{3,}", cleaned)) < 3:
        return False, "too_short"
    return True, ""


def detect_assistant_visual_conflicts(reply: str) -> list[str]:
    cleaned = normalize_memory_text(reply)
    if not cleaned:
        return []

    resolve_visual_conflicts(source="reply_check")
    visual_state = ensure_visual_state_shape(scene_memory.get("visual_state"))
    lowered = cleaned.lower()
    conflicts: list[str] = []

    if visual_state.get("body_state") == "covered" and VISUAL_CONTRADICTION_CLOTHING_REGEX.search(cleaned):
        conflicts.append("Reply mentions clothing even though the current body state is covered.")

    if visual_state.get("overlay"):
        overlay = str(visual_state["overlay"]).lower()
        if any(token in overlay for token in ("towel", "robe", "cover-up", "sarong")) and VISUAL_covered_MENTION_REGEX.search(cleaned):
            conflicts.append(f"Reply describes her as covered even though the current overlay is {visual_state['overlay']}.")

    if visual_state.get("base_outfit") and visual_state.get("body_state") == "covered":
        base_outfit = str(visual_state["base_outfit"]).lower()
        outfit_keywords = [token for token in re.findall(r"[a-z]+", base_outfit) if len(token) > 2]
        mentioned_clothing = {m.group(0).lower() for m in VISUAL_CONTRADICTION_CLOTHING_REGEX.finditer(cleaned)}
        if mentioned_clothing and not any(token in lowered for token in outfit_keywords):
            conflicts.append(f"Reply mentions clothing that may conflict with the current base outfit: {visual_state['base_outfit']}.")

    return conflicts


def build_visual_reply_correction_prompt(user_message: str, original_reply: str, conflicts: list[str]) -> str:
    resolve_visual_conflicts(source="reply_correction")
    visual_state = ensure_visual_state_shape(scene_memory.get("visual_state"))
    scene_state = build_compact_scene_state()
    wardrobe_summary = build_wardrobe_summary()
    conflict_lines = "\n".join(f"- {item}" for item in conflicts)
    return (
        "You are correcting a roleplay reply to match authoritative visual continuity.\n\n"
        f"Current Scene State:\n{scene_state or 'none'}\n\n"
        f"Resolved Visual State:\n"
        f"- body_state: {visual_state.get('body_state')}\n"
        f"- base_outfit: {visual_state.get('base_outfit') or 'none'}\n"
        f"- overlay: {visual_state.get('overlay') or 'none'}\n"
        f"- wetness: {visual_state.get('wetness') or 'none'}\n"
        f"- wardrobe summary: {wardrobe_summary or 'none'}\n\n"
        f"User message:\n{user_message}\n\n"
        f"Original assistant reply:\n{original_reply}\n\n"
        f"Detected continuity problems:\n{conflict_lines}\n\n"
        "Rewrite the assistant reply so it keeps the same intent, tone, POV, energy level, and expressive tags, "
        "but fixes the wardrobe/body-state contradictions. "
        "Do not explain the correction. Output only the corrected assistant reply."
    )


async def maybe_correct_assistant_visual_reply(user_message: str, reply: str) -> tuple[str, list[str]]:
    conflicts = detect_assistant_visual_conflicts(reply)
    if not conflicts:
        return reply, []

    correction_prompt = build_visual_reply_correction_prompt(user_message, reply, conflicts)
    corrected = strip_private_reasoning(
        await generate_with_ollama_options(
            correction_prompt,
            num_ctx=OLLAMA_CHAT_NUM_CTX,
            num_predict=OLLAMA_CHAT_NUM_PREDICT,
        )
    ).strip()
    if not corrected:
        return reply, conflicts

    corrected_conflicts = detect_assistant_visual_conflicts(corrected)
    if len(corrected_conflicts) < len(conflicts):
        return corrected, conflicts
    return reply, conflicts


def _classify_clothing_context(lowered_text: str, match_start: int, match_end: int) -> str:
    context = lowered_text[max(0, match_start - 80):match_start]
    suffix = lowered_text[match_end:match_end + 48]
    if HELD_PREFIX_REGEX.search(context):
        return "held"
    if REMOVAL_SUFFIX_REGEX.search(suffix):
        return "removed"
    if REMOVAL_PREFIX_REGEX.search(context) or ABSENCE_PREFIX_REGEX.search(context):
        return "removed"
    return "worn"


def _extract_latest_clothing_signal(text: str, regex: re.Pattern[str]) -> tuple[re.Match[str] | None, bool]:
    lowered = text.lower()
    chosen = None
    removed = False
    for match in regex.finditer(text):
        meaning = _classify_clothing_context(lowered, match.start(), match.end())
        if meaning == "held":
            continue
        if meaning == "removed":
            removed = True
            continue
        chosen = match
    return chosen, removed


def _extract_latest_full_outfit_signal(text: str) -> tuple[re.Match[str] | None, bool]:
    candidates = []
    removed = False
    for regex in (FULL_OUTFIT_REGEX, SLIP_OUTFIT_REGEX):
        match, removed_flag = _extract_latest_clothing_signal(text, regex)
        if match:
            candidates.append(match)
        removed = removed or removed_flag
    if not candidates:
        return None, removed
    return max(candidates, key=lambda m: m.start()), removed


def _extract_match_item(match: re.Match[str]) -> str:
    groups = match.groupdict()
    return (groups.get("item") or match.group(1)).lower()


def infer_location_from_text(text: str) -> str | None:
    lowered = text.lower()
    if any(token in lowered for token in ("ancient rome", "spartacus", "spartakas")) or re.search(r"\brome\b", lowered):
        if re.search(r"\bhall\b", lowered):
            return "ancient Roman hall"
        if re.search(r"\bhouse|home|villa\b", lowered):
            return "ancient Roman villa"
        return "ancient Rome"
    keywords = [
        "shower stall",
        "shower",
        "bathtub",
        "bath tub",
        "bath",
        "spa",
        "changing room",
        "dressing room",
        "coffee shop",
        "airport",
        "terminal",
        "bedroom",
        "bathroom",
        "balcony",
        "rooftop",
        "kitchen",
        "office",
        "castle",
        "forest",
        "garden",
        "beach",
        "street",
        "plane",
        "car",
        "pool",
        "hall",
        "gym",
        "cafe",
        "pub",
        "bar",
        "room",
        "shop",
        "store",
    ]
    for keyword in keywords:
        if re.search(r"\b" + re.escape(keyword) + r"\b", lowered):
            return keyword
    return None


def _normalize_scene_correction_key(raw_key: str) -> str | None:
    key = raw_key.strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "setting": "current_setting",
        "scene": "current_setting",
        "location": "current_setting",
        "place": "current_setting",
        "s": "current_setting",
        "character": "main_character",
        "main_character": "main_character",
        "name": "main_character",
        "top": "top",
        "shirt": "top",
        "topwear": "top",
        "t": "top",
        "bottom": "bottom",
        "b": "bottom",
        "pants": "bottom",
        "skirt": "bottom",
        "shorts": "bottom",
        "outfit": "full_outfit",
        "full_outfit": "full_outfit",
        "look": "full_outfit",
        "outerwear": "outerwear",
        "jacket": "outerwear",
        "footwear": "footwear",
        "shoes": "footwear",
        "wetness": "wetness",
        "style": "style",
        "pose": "pose",
        "body_position": "pose",
        "camera": "camera",
        "angle": "camera",
        "expression": "expression",
        "lighting": "lighting",
        "mood": "mood",
        "environment": "environment",
        "action": "action",
        "held_object": "held_object",
        "object": "held_object",
        "prop": "held_object",
        "h": "held_object",
        "seat": "seat_position",
        "seat_position": "seat_position",
        "user_pov": "user_pov",
        "pov": "user_pov",
    }
    return aliases.get(key)


def parse_scene_correction_command(text: str) -> dict[str, object] | None:
    message = (text or "").strip()
    match = SCENE_FIX_REGEX.match(message) or SCENE_BLOCK_REGEX.match(message)
    if not match:
        return None

    body = (match.group("body") or "").strip()
    if not body:
        return {}

    updates: dict[str, object] = {}
    for raw_part in [part.strip() for part in re.split(r"[;,\n]+", body) if part.strip()]:
        if "=" in raw_part:
            raw_key, raw_value = raw_part.split("=", 1)
        elif ":" in raw_part:
            raw_key, raw_value = raw_part.split(":", 1)
        else:
            continue

        canonical_key = _normalize_scene_correction_key(raw_key)
        if not canonical_key:
            continue

        value = raw_value.strip().strip('"').strip("'")
        lowered_value = value.lower()
        if lowered_value in {"none", "null", "clear", "reset", "empty", "blank"}:
            updates[canonical_key] = None
        elif canonical_key == "user_pov":
            updates[canonical_key] = lowered_value in {"1", "true", "yes", "y", "on"}
        else:
            updates[canonical_key] = value

    return updates


def is_scene_status_command(text: str) -> bool:
    return bool(SCENE_STATUS_REGEX.match((text or "").strip()))


def is_outfit_status_command(text: str) -> bool:
    return bool(OUTFIT_STATUS_REGEX.match((text or "").strip()))


def parse_director_note_command(text: str) -> str | None:
    match = DIRECTOR_NOTE_REGEX.match((text or "").strip())
    if not match:
        return None
    body = (match.group("body") or "").strip()
    return body or ""


def is_help_command(text: str) -> bool:
    return bool(HELP_COMMAND_REGEX.match((text or "").strip()))


def is_stuck_command(text: str) -> bool:
    return bool(STUCK_COMMAND_REGEX.match((text or "").strip()))


def add_director_note(note: str, max_notes: int = 6) -> str:
    cleaned = re.sub(r"\s+", " ", (note or "").strip())
    if not cleaned:
        return ""
    notes = scene_memory.setdefault("director_notes", [])
    notes.append(cleaned)
    scene_memory["director_notes"] = notes[-max_notes:]
    return cleaned


def build_director_notes_text() -> str:
    notes = scene_memory.get("director_notes") or []
    if not notes:
        return "[Director notes: none]"
    return "[Director notes: " + " | ".join(notes[-4:]) + "]"


def build_help_text() -> str:
    return "\n".join([
        "[Available commands]",
        "/help - show this command list",
        "/scene or /state - show stored scene memory",
        "/outfit or /wardrobe - show stored outfit memory",
        "/memory - show pinned memory and rolling summary",
        "/memory pin facts: <text> - pin a fact manually",
        "/memory unpin facts: <index or exact text> - remove a pinned fact",
        "/memory add summary: <text> - add a rolling summary line manually",
        "/memory remove summary: <index or exact text> - remove a summary line",
        "/memory clear summary|pinned|all - clear editable memory sections",
        "/memory refresh - rebuild from saved chat history",
        "/memory reset - discard manual memory edits and rebuild automatically",
        "/fix key=value; key=value - force-update scene memory",
        "Example: /fix top=pink top; bottom=black skirt; setting=car",
        "/director <note> - add a hidden director note Keer should follow",
        "Use /fix for exact memory values; use /director for guidance Keer should listen to.",
        "Example: /director Keep calling it a pink top, not a shirt.",
        "/stuck - ask Keer to proactively move the story forward",
        "Voice tab - hold to talk for short spoken replies in the same chat history",
        "[[scene: key=value; key=value]] also works as a structured scene update block",
    ])


# =============================================================================
# LONG-TERM MEMORY SYSTEM
# =============================================================================
def normalize_memory_text(text: str) -> str:
    cleaned = strip_private_reasoning(text)
    cleaned = re.sub(r"\[IMAGE:\s*.*?\]", "", cleaned, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def is_memory_worthy_message(role: str, text: str) -> bool:
    cleaned = normalize_memory_text(text)
    if not cleaned:
        return False
    if cleaned.startswith("/"):
        return False
    if IMAGE_STATUS_LINE_REGEX.match(cleaned):
        return False
    if cleaned.startswith("[") and cleaned.endswith("]"):
        return False
    if role == "assistant" and cleaned.startswith("Generating (User POV):"):
        return False
    return True


def truncate_memory_text(text: str, limit: int = MEMORY_SNIPPET_CHAR_LIMIT) -> str:
    if len(text) <= limit:
        return text
    clipped = text[: limit + 1]
    if " " in clipped:
        clipped = clipped.rsplit(" ", 1)[0]
    return clipped.rstrip(" ,.;:-") + "..."


def extract_memory_snippet(role: str, text: str) -> str:
    cleaned = normalize_memory_text(text)
    if not cleaned:
        return ""

    if role == "assistant":
        quoted = [item.strip() for item in INLINE_QUOTE_REGEX.findall(cleaned) if item.strip()]
        if quoted:
            return truncate_memory_text(quoted[0])

    sentences = [part.strip(" \"'*") for part in re.split(r"(?<=[.!?])\s+", cleaned) if part.strip()]
    for sentence in sentences:
        if len(sentence) >= 12:
            return truncate_memory_text(sentence)
    return truncate_memory_text(cleaned)


def build_memory_bullet(role: str, text: str) -> str:
    if not is_memory_worthy_message(role, text):
        return ""
    snippet = extract_memory_snippet(role, text)
    if not snippet:
        return ""
    speaker = "Lucky" if role == "user" else "Keer"
    return f"{speaker}: {snippet}"


def dedupe_text_list(items: list[str], limit: int) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for item in reversed(items):
        normalized = re.sub(r"\s+", " ", (item or "").strip()).lower()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(item.strip())
    deduped.reverse()
    return deduped[-limit:]


def ensure_pinned_memory_shape(pinned_memory: dict | None = None) -> dict:
    base = {"instructions": [], "preferences": [], "facts": []}
    if not isinstance(pinned_memory, dict):
        return base
    shaped = {}
    for key, default in base.items():
        values = pinned_memory.get(key)
        shaped[key] = list(values) if isinstance(values, list) else list(default)
    return shaped


def ensure_memory_list(value) -> list[str]:
    return list(value) if isinstance(value, list) else []


def ensure_story_state_shape(value: dict | None = None) -> dict:
    base = {
        "relationship_tone": None,
        "active_goal": None,
        "current_focus": None,
        "open_loops": [],
        "recent_promises": [],
    }
    if not isinstance(value, dict):
        return base
    shaped = dict(base)
    for key in ("relationship_tone", "active_goal", "current_focus"):
        candidate = value.get(key)
        shaped[key] = candidate.strip() if isinstance(candidate, str) and candidate.strip() else None
    for key in ("open_loops", "recent_promises"):
        shaped[key] = ensure_memory_list(value.get(key))
    return shaped


def ensure_memory_detail_list(value) -> list[dict]:
    details: list[dict] = []
    if not isinstance(value, list):
        return details
    for item in value:
        if not isinstance(item, dict):
            continue
        text = truncate_memory_text(re.sub(r"\s+", " ", str(item.get("text", "")).strip()), limit=140)
        if not text:
            continue
        detail = {
            "text": text,
            "origin": str(item.get("origin") or "auto"),
            "source_role": str(item.get("source_role") or ""),
            "source_preview": truncate_memory_text(re.sub(r"\s+", " ", str(item.get("source_preview", "")).strip()), limit=160),
            "source_message_id": str(item.get("source_message_id") or ""),
            "created_at": float(item.get("created_at") or 0.0),
        }
        details.append(detail)
    return details


def ensure_pinned_memory_details_shape(value: dict | None = None) -> dict:
    base = {"instructions": [], "preferences": [], "facts": []}
    if not isinstance(value, dict):
        return base
    shaped = {}
    for key in base:
        shaped[key] = ensure_memory_detail_list(value.get(key))
    return shaped


def build_memory_detail(
    text: str,
    *,
    origin: str,
    source_role: str = "",
    source_preview: str = "",
    source_message_id: str = "",
    created_at: float | None = None,
) -> dict:
    return {
        "text": truncate_memory_text(re.sub(r"\s+", " ", (text or "").strip()), limit=140),
        "origin": origin or "auto",
        "source_role": source_role or "",
        "source_preview": truncate_memory_text(re.sub(r"\s+", " ", (source_preview or "").strip()), limit=160),
        "source_message_id": source_message_id or "",
        "created_at": float(created_at if created_at is not None else time.time()),
    }


def normalize_memory_item_key(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


def normalize_memory_bucket(bucket: str | None) -> str | None:
    aliases = {
        "instruction": "instructions",
        "instructions": "instructions",
        "pref": "preferences",
        "preference": "preferences",
        "preferences": "preferences",
        "fact": "facts",
        "facts": "facts",
        "summary": "summary",
        "rolling summary": "summary",
        "rolling_summary": "summary",
        "pinned": "pinned",
        "all": "all",
    }
    return aliases.get(re.sub(r"\s+", " ", (bucket or "").strip().lower()))


def get_manual_pinned_memory() -> dict:
    manual = ensure_pinned_memory_shape(scene_memory.get("manual_pinned_memory"))
    scene_memory["manual_pinned_memory"] = manual
    return manual


def get_manual_pinned_memory_details() -> dict:
    details = ensure_pinned_memory_details_shape(scene_memory.get("manual_pinned_memory_details"))
    scene_memory["manual_pinned_memory_details"] = details
    return details


def get_removed_pinned_memory() -> dict:
    removed = ensure_pinned_memory_shape(scene_memory.get("removed_pinned_memory"))
    scene_memory["removed_pinned_memory"] = removed
    return removed


def get_manual_summary_items() -> list[str]:
    items = ensure_memory_list(scene_memory.get("manual_rolling_summary"))
    scene_memory["manual_rolling_summary"] = items
    return items


def get_manual_summary_details() -> list[dict]:
    details = ensure_memory_detail_list(scene_memory.get("manual_rolling_summary_details"))
    scene_memory["manual_rolling_summary_details"] = details
    return details


def get_removed_summary_items() -> list[str]:
    items = ensure_memory_list(scene_memory.get("removed_rolling_summary"))
    scene_memory["removed_rolling_summary"] = items
    return items


def bump_memory_override_revision() -> None:
    current = int(scene_memory.get("memory_override_revision") or 0)
    scene_memory["memory_override_revision"] = current + 1
    mark_memory_dirty()


def add_pinned_memory_fact(pinned_memory: dict, bucket: str, fact: str) -> None:
    if bucket not in pinned_memory:
        return
    cleaned = truncate_memory_text(re.sub(r"\s+", " ", fact.strip(" \"'*")), limit=140)
    if not cleaned:
        return
    existing = pinned_memory[bucket]
    normalized = cleaned.lower()
    existing[:] = [item for item in existing if item.lower() != normalized]
    existing.append(cleaned)
    pinned_memory[bucket] = existing[-PINNED_MEMORY_MAX_ITEMS:]


def iter_memory_sentences(text: str) -> list[str]:
    cleaned = normalize_memory_text(text)
    if not cleaned:
        return []
    parts = re.split(r"[\r\n]+|(?<=[.!?])\s+", cleaned)
    return [part.strip(" \"'*") for part in parts if part.strip()]


def collect_pinned_memory_from_text(role: str, text: str, pinned_memory: dict) -> None:
    if role != "user" or not is_memory_worthy_message(role, text):
        return

    instruction_markers = (
        "remember", "don't forget", "do not forget", "make sure", "keep calling", "call it",
        "do not change", "don't change", "use the same", "keep the same", "stick to", "refer to",
        "i want you to", "i need you to",
    )
    preference_markers = (
        "i like", "i love", "i prefer", "i don't want", "i do not want", "i hate", "i dislike",
    )
    fact_markers = (
        "my name is", "call me", "we are in", "we're in", "the setting is",
    )

    for sentence in iter_memory_sentences(text):
        lowered = sentence.lower()
        if len(sentence) > 180:
            continue
        if any(marker in lowered for marker in instruction_markers):
            add_pinned_memory_fact(pinned_memory, "instructions", sentence)
        elif any(marker in lowered for marker in preference_markers):
            add_pinned_memory_fact(pinned_memory, "preferences", sentence)
        elif any(marker in lowered for marker in fact_markers):
            add_pinned_memory_fact(pinned_memory, "facts", sentence)


def _detail_map(details: list[dict]) -> dict[str, dict]:
    mapped: dict[str, dict] = {}
    for detail in ensure_memory_detail_list(details):
        mapped[normalize_memory_item_key(detail.get("text"))] = detail
    return mapped


def derive_story_state(conversation_entries: list[dict]) -> dict:
    recent_entries = conversation_entries[-MEMORY_STORY_MESSAGE_WINDOW:]
    story_state = ensure_story_state_shape(scene_memory.get("story_state"))
    if not recent_entries:
        return story_state

    tone_patterns = {
        "close": re.compile(r"\b(kiss|touch|close|closer|hum|pant|whisper|desire|ache|shiver|tremble|need you)\b", re.IGNORECASE),
        "playful": re.compile(r"\b(tease|teasing|laugh|chuckle|grin|smirk|wink|playful|cheeky)\b", re.IGNORECASE),
        "supportive": re.compile(r"\b(safe|okay|breathe|gentle|careful|support|steady|comfort)\b", re.IGNORECASE),
        "tense": re.compile(r"\b(angry|upset|tense|frustrated|argue|fight|annoyed)\b", re.IGNORECASE),
    }
    tone_scores = {key: 0 for key in tone_patterns}
    open_loops: list[str] = []
    promises: list[str] = []
    active_goal = None
    current_focus = None

    for entry in recent_entries:
        content = normalize_memory_text(entry.get("content", ""))
        if not content:
            continue
        if current_focus is None:
            current_focus = extract_memory_snippet(entry.get("role", ""), content)
        for tone, pattern in tone_patterns.items():
            if pattern.search(content):
                tone_scores[tone] += 1
        if entry.get("role") == "user":
            if not active_goal:
                for sentence in iter_memory_sentences(content):
                    lowered = sentence.lower()
                    if any(marker in lowered for marker in ("let's", "lets", "we should", "can we", "i want", "i need", "remember", "make sure", "keep")):
                        active_goal = truncate_memory_text(sentence, limit=120)
                        break
            for sentence in iter_memory_sentences(content):
                lowered = sentence.lower()
                if sentence.endswith("?") or any(marker in lowered for marker in ("remember", "don't forget", "do not forget", "make sure", "keep")):
                    open_loops.append(truncate_memory_text(sentence, limit=120))
        elif entry.get("role") == "assistant":
            for sentence in iter_memory_sentences(content):
                lowered = sentence.lower()
                if re.search(r"\b(i'll|i will|we'll|we will|let me|i can|we can|i'm going to|i am going to)\b", lowered):
                    promises.append(truncate_memory_text(sentence, limit=120))

    tone = None
    if any(tone_scores.values()):
        tone = max(tone_scores.items(), key=lambda item: item[1])[0]

    story_state["relationship_tone"] = tone or story_state.get("relationship_tone")
    story_state["active_goal"] = active_goal or story_state.get("active_goal")
    story_state["current_focus"] = current_focus or story_state.get("current_focus")
    story_state["open_loops"] = dedupe_text_list(open_loops, MEMORY_STORY_OPEN_LOOP_MAX_ITEMS)
    story_state["recent_promises"] = dedupe_text_list(promises, MEMORY_STORY_PROMISE_MAX_ITEMS)
    return ensure_story_state_shape(story_state)


def build_story_state_text() -> str:
    story_state = ensure_story_state_shape(scene_memory.get("story_state"))
    lines = []
    if story_state.get("relationship_tone"):
        lines.append(f"- Relationship Tone: {story_state['relationship_tone']}")
    if story_state.get("active_goal"):
        lines.append(f"- Active Goal: {story_state['active_goal']}")
    if story_state.get("current_focus"):
        lines.append(f"- Current Focus: {story_state['current_focus']}")
    for item in story_state.get("open_loops", [])[:MEMORY_STORY_OPEN_LOOP_MAX_ITEMS]:
        lines.append(f"- Open Loop: {item}")
    for item in story_state.get("recent_promises", [])[:MEMORY_STORY_PROMISE_MAX_ITEMS]:
        lines.append(f"- Recent Promise: {item}")
    return "\n".join(lines)


def build_memory_manual_signature(session: dict) -> str:
    payload = {
        "session_id": session.get("id"),
        "message_count": len(session.get("messages", [])),
        "updated_at": session.get("updated_at", 0),
        "manual_pinned_memory": ensure_pinned_memory_shape(scene_memory.get("manual_pinned_memory")),
        "removed_pinned_memory": ensure_pinned_memory_shape(scene_memory.get("removed_pinned_memory")),
        "manual_rolling_summary": ensure_memory_list(scene_memory.get("manual_rolling_summary")),
        "removed_rolling_summary": ensure_memory_list(scene_memory.get("removed_rolling_summary")),
        "memory_override_revision": int(scene_memory.get("memory_override_revision") or 0),
    }
    return hashlib.sha1(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def get_long_term_memory_data(force: bool = False) -> dict:
    session = ensure_session()
    session_id = session.get("id")
    message_count = len(session.get("messages", []))
    manual_signature = build_memory_manual_signature(session)
    if (
        not force
        and not long_term_memory_cache.get("dirty")
        and long_term_memory_cache.get("session_id") == session_id
        and long_term_memory_cache.get("message_count") == message_count
        and long_term_memory_cache.get("manual_signature") == manual_signature
    ):
        return long_term_memory_cache

    conversation_entries = [
        {
            "id": msg.get("id") or "",
            "role": msg.get("role", ""),
            "content": msg.get("content", ""),
            "timestamp": float(msg.get("timestamp") or 0.0),
        }
        for msg in session.get("messages", [])
        if msg.get("role") in {"user", "assistant"} and is_memory_worthy_message(msg.get("role", ""), msg.get("content", ""))
    ]

    auto_pinned = ensure_pinned_memory_shape()
    auto_pinned_details = {"instructions": [], "preferences": [], "facts": []}
    seen_pinned_keys = {bucket: set() for bucket in ("instructions", "preferences", "facts")}
    for entry in conversation_entries:
        before_keys = {
            bucket: {normalize_memory_item_key(item) for item in auto_pinned.get(bucket, [])}
            for bucket in ("instructions", "preferences", "facts")
        }
        collect_pinned_memory_from_text(entry["role"], entry["content"], auto_pinned)
        preview = extract_memory_snippet(entry["role"], entry["content"])
        for bucket in ("instructions", "preferences", "facts"):
            for item in auto_pinned.get(bucket, []):
                key = normalize_memory_item_key(item)
                if key in seen_pinned_keys[bucket]:
                    continue
                if key not in before_keys[bucket]:
                    auto_pinned_details[bucket].append(
                        build_memory_detail(
                            item,
                            origin="auto",
                            source_role=entry["role"],
                            source_preview=preview,
                            source_message_id=entry["id"],
                            created_at=entry["timestamp"],
                        )
                    )
                seen_pinned_keys[bucket].add(key)

    older_messages = conversation_entries[:-MEMORY_RECENT_MESSAGE_KEEP] if len(conversation_entries) > MEMORY_RECENT_MESSAGE_KEEP else []
    auto_summary: list[str] = []
    auto_summary_details: list[dict] = []
    older_candidate_entries: list[dict] = []
    total = max(1, len(older_messages))
    for index, entry in enumerate(older_messages):
        bullet = build_memory_bullet(entry["role"], entry["content"])
        if not bullet:
            continue
        candidate_text = normalize_memory_text(entry["content"])
        preview = extract_memory_snippet(entry["role"], entry["content"])
        auto_summary.append(bullet)
        auto_summary_details.append(
            build_memory_detail(
                bullet,
                origin="auto",
                source_role=entry["role"],
                source_preview=preview,
                source_message_id=entry["id"],
                created_at=entry["timestamp"],
            )
        )
        older_candidate_entries.append(
            {
                "text": candidate_text,
                "bullet": bullet,
                "tokens": extract_relevance_tokens(candidate_text),
                "index": index,
                "total": total,
            }
        )

    manual_pinned = get_manual_pinned_memory()
    manual_pinned_details = get_manual_pinned_memory_details()
    removed_pinned = get_removed_pinned_memory()
    manual_summary = get_manual_summary_items()
    manual_summary_details = get_manual_summary_details()
    removed_summary = get_removed_summary_items()
    existing_pinned_details = ensure_pinned_memory_details_shape(scene_memory.get("pinned_memory_details"))
    existing_summary_details = ensure_memory_detail_list(scene_memory.get("rolling_summary_details"))

    final_pinned = ensure_pinned_memory_shape()
    final_pinned_details = {"instructions": [], "preferences": [], "facts": []}
    auto_pinned_detail_maps = {bucket: _detail_map(auto_pinned_details.get(bucket, [])) for bucket in ("instructions", "preferences", "facts")}
    manual_pinned_detail_maps = {bucket: _detail_map(manual_pinned_details.get(bucket, [])) for bucket in ("instructions", "preferences", "facts")}
    existing_pinned_detail_maps = {bucket: _detail_map(existing_pinned_details.get(bucket, [])) for bucket in ("instructions", "preferences", "facts")}
    for bucket in ("instructions", "preferences", "facts"):
        removed_keys = {normalize_memory_item_key(item) for item in removed_pinned.get(bucket, [])}
        filtered_bucket = [item for item in auto_pinned.get(bucket, []) if normalize_memory_item_key(item) not in removed_keys]
        combined_bucket = dedupe_text_list(filtered_bucket + manual_pinned.get(bucket, []), PINNED_MEMORY_MAX_ITEMS)
        final_pinned[bucket] = combined_bucket
        for item in combined_bucket:
            key = normalize_memory_item_key(item)
            detail = (
                manual_pinned_detail_maps[bucket].get(key)
                or auto_pinned_detail_maps[bucket].get(key)
                or existing_pinned_detail_maps[bucket].get(key)
                or build_memory_detail(item, origin="auto")
            )
            detail["text"] = item
            final_pinned_details[bucket].append(detail)

    removed_summary_keys = {normalize_memory_item_key(item) for item in removed_summary}
    filtered_summary = [item for item in auto_summary if normalize_memory_item_key(item) not in removed_summary_keys]
    final_summary = dedupe_text_list(filtered_summary + manual_summary, ROLLING_SUMMARY_MAX_ITEMS)
    auto_summary_detail_map = _detail_map(auto_summary_details)
    manual_summary_detail_map = _detail_map(manual_summary_details)
    existing_summary_detail_map = _detail_map(existing_summary_details)
    final_summary_details: list[dict] = []
    for item in final_summary:
        key = normalize_memory_item_key(item)
        detail = (
            manual_summary_detail_map.get(key)
            or auto_summary_detail_map.get(key)
            or existing_summary_detail_map.get(key)
            or build_memory_detail(item, origin="auto")
        )
        detail["text"] = item
        final_summary_details.append(detail)

    story_state = derive_story_state(conversation_entries)
    long_term_memory_cache.update(
        {
            "dirty": False,
            "session_id": session_id,
            "message_count": message_count,
            "manual_signature": manual_signature,
            "conversation_entries": conversation_entries,
            "older_candidate_entries": older_candidate_entries,
            "pinned_memory": ensure_pinned_memory_shape(final_pinned),
            "pinned_memory_details": ensure_pinned_memory_details_shape(final_pinned_details),
            "rolling_summary": list(final_summary),
            "rolling_summary_details": ensure_memory_detail_list(final_summary_details),
            "story_state": ensure_story_state_shape(story_state),
        }
    )
    return long_term_memory_cache


def refresh_long_term_memory(force: bool = False) -> None:
    data = get_long_term_memory_data(force=force)
    scene_memory["pinned_memory"] = ensure_pinned_memory_shape(data.get("pinned_memory"))
    scene_memory["pinned_memory_details"] = ensure_pinned_memory_details_shape(data.get("pinned_memory_details"))
    scene_memory["rolling_summary"] = list(data.get("rolling_summary") or [])
    scene_memory["rolling_summary_details"] = ensure_memory_detail_list(data.get("rolling_summary_details"))
    scene_memory["story_state"] = ensure_story_state_shape(data.get("story_state"))
    scene_memory["summary_message_count"] = len(data.get("older_candidate_entries") or [])


def build_pinned_memory_text() -> str:
    refresh_long_term_memory()
    pinned_memory = ensure_pinned_memory_shape(scene_memory.get("pinned_memory"))
    labels = {
        "instructions": "Instructions",
        "preferences": "Preferences",
        "facts": "Facts",
    }
    lines = []
    for key in ("instructions", "preferences", "facts"):
        for item in pinned_memory.get(key, [])[-3:]:
            lines.append(f"- {labels[key]}: {item}")
    return "\n".join(lines)


def build_rolling_summary_text(limit: int = ROLLING_SUMMARY_VISIBLE_ITEMS) -> str:
    refresh_long_term_memory()
    summary_items = scene_memory.get("rolling_summary") or []
    visible_items = summary_items[-limit:]
    return "\n".join(f"- {item}" for item in visible_items if item)


def extract_relevance_tokens(text: str) -> set[str]:
    cleaned = normalize_memory_text(text).lower()
    tokens: set[str] = set()
    for token in MEMORY_TOKEN_REGEX.findall(cleaned):
        token = token.strip("'")
        if len(token) < 3:
            continue
        if token.endswith("'s"):
            token = token[:-2]
        elif token.endswith("s") and len(token) > 4:
            token = token[:-1]
        if token in MEMORY_STOPWORDS:
            continue
        tokens.add(token)
    return tokens


def build_relevant_memory_text(message: str, limit: int = RELEVANT_MEMORY_MAX_ITEMS) -> str:
    data = get_long_term_memory_data()
    older_candidate_entries = list(data.get("older_candidate_entries") or [])
    if not older_candidate_entries:
        return ""

    query_tokens = extract_relevance_tokens(message)
    generic_query = len(query_tokens) < 2
    if generic_query:
        query_tokens.update(extract_relevance_tokens(build_compact_scene_state()))
        query_tokens.update(extract_relevance_tokens(build_pinned_memory_text()))

    scored: list[tuple[float, int, str]] = []
    total = max(1, len(older_candidate_entries))
    for candidate in older_candidate_entries:
        candidate_text = candidate.get("text", "")
        bullet = candidate.get("bullet", "")
        candidate_tokens = set(candidate.get("tokens") or [])
        index = int(candidate.get("index") or 0)
        if not candidate_text or not bullet:
            continue

        overlap = query_tokens & candidate_tokens
        base_score = float(len(overlap) * 4)

        if generic_query:
            if scene_memory.get("current_setting") and scene_memory["current_setting"].lower() in candidate_text.lower():
                base_score += 1.0
            if scene_memory.get("main_character") and scene_memory["main_character"].lower() in candidate_text.lower():
                base_score += 1.0

            for value in scene_memory.get("wardrobe", {}).values():
                if isinstance(value, str) and value and value.lower() in candidate_text.lower():
                    base_score += 0.75

            visual_state = ensure_visual_state_shape(scene_memory.get("visual_state"))
            for key in ("body_state", "base_outfit", "overlay", "wetness", "style"):
                value = visual_state.get(key)
                if isinstance(value, str) and value and value.lower() in candidate_text.lower():
                    base_score += 0.75

        if base_score <= 0:
            continue

        score = base_score + (index / total)
        scored.append((score, index, bullet))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    relevant_lines = dedupe_text_list([item[2] for item in scored], limit)

    if not relevant_lines and generic_query:
        summary_items = scene_memory.get("rolling_summary") or []
        relevant_lines = summary_items[-min(3, limit):]

    return "\n".join(f"- {line}" for line in relevant_lines if line)


def build_long_term_memory_block(message: str, *, relevant_limit: int = RELEVANT_MEMORY_MAX_ITEMS) -> str:
    refresh_long_term_memory()
    sections = []

    story_state_text = build_story_state_text()
    if story_state_text:
        sections.append(f"Story State:\n{story_state_text}\n\n")

    pinned_text = build_pinned_memory_text()
    if pinned_text:
        sections.append(f"Pinned Memory:\n{pinned_text}\n\n")

    summary_text = build_rolling_summary_text()
    if summary_text:
        sections.append(f"Rolling Summary Of Older Conversation:\n{summary_text}\n\n")

    relevant_text = build_relevant_memory_text(message, limit=relevant_limit)
    if relevant_text:
        sections.append(f"Relevant Older Moments:\n{relevant_text}\n\n")

    return "".join(sections)


def build_image_memory_block(message: str, *, relevant_limit: int = 2) -> str:
    refresh_long_term_memory()
    sections = []

    pinned_text = build_pinned_memory_text()
    if pinned_text:
        sections.append(f"Pinned Memory:\n{pinned_text}\n\n")

    relevant_text = build_relevant_memory_text(message, limit=max(1, relevant_limit))
    if relevant_text:
        sections.append(f"Relevant Older Moments:\n{relevant_text}\n\n")

    return "".join(sections)


def parse_memory_command(text: str) -> dict[str, str] | None:
    match = MEMORY_COMMAND_REGEX.match((text or "").strip())
    if not match:
        return None

    body = (match.group("body") or "").strip()
    if not body or body.lower() in {"show", "status", "view"}:
        return {"action": "show"}

    lowered = body.lower()
    if lowered in {"refresh", "rebuild"}:
        return {"action": "refresh"}
    if lowered in {"reset", "defaults"}:
        return {"action": "reset"}

    pin_match = re.match(r"^(pin|unpin)\s+([a-z_ ]+?)\s*(?:=|:)\s*(.+)$", body, re.IGNORECASE | re.DOTALL)
    if pin_match:
        action = pin_match.group(1).lower()
        bucket = normalize_memory_bucket(pin_match.group(2))
        value = pin_match.group(3).strip()
        if bucket in {"instructions", "preferences", "facts"} and value:
            return {"action": action, "bucket": bucket, "value": value}

    summary_match = re.match(r"^(add|remove)\s+summary(?:\s*(?:=|:)\s*|\s+)(.+)$", body, re.IGNORECASE | re.DOTALL)
    if summary_match:
        action = summary_match.group(1).lower()
        value = summary_match.group(2).strip()
        if value:
            return {"action": action, "bucket": "summary", "value": value}

    clear_match = re.match(r"^clear\s+([a-z_ ]+)$", body, re.IGNORECASE)
    if clear_match:
        target = normalize_memory_bucket(clear_match.group(1))
        if target in {"summary", "pinned", "instructions", "preferences", "facts", "all"}:
            return {"action": "clear", "target": target}

    return {"action": "invalid", "value": body}


def resolve_memory_item(items: list[str], raw_target: str) -> str | None:
    target = (raw_target or "").strip()
    if not target:
        return None
    if target.startswith("#"):
        target = target[1:].strip()
    if target.isdigit():
        index = int(target) - 1
        if 0 <= index < len(items):
            return items[index]
        return None

    normalized = normalize_memory_item_key(target)
    for item in items:
        if normalize_memory_item_key(item) == normalized:
            return item
    return None


def build_memory_status_text() -> str:
    refresh_long_term_memory()
    pinned_memory = ensure_pinned_memory_shape(scene_memory.get("pinned_memory"))
    pinned_details = ensure_pinned_memory_details_shape(scene_memory.get("pinned_memory_details"))
    rolling_summary = list(scene_memory.get("rolling_summary") or [])
    rolling_summary_details = ensure_memory_detail_list(scene_memory.get("rolling_summary_details"))
    story_state = ensure_story_state_shape(scene_memory.get("story_state"))

    def detail_label(detail: dict | None) -> str:
        if not isinstance(detail, dict):
            return ""
        origin = str(detail.get("origin") or "").strip().lower()
        source_role = str(detail.get("source_role") or "").strip().lower()
        if origin == "manual":
            return "manual"
        if source_role == "user":
            return "auto from Lucky"
        if source_role == "assistant":
            return "auto from Keer"
        return origin or ""

    lines = ["[Memory]"]
    story_lines = []
    if story_state.get("relationship_tone"):
        story_lines.append(f"- relationship tone = {story_state['relationship_tone']}")
    if story_state.get("active_goal"):
        story_lines.append(f"- active goal = {story_state['active_goal']}")
    if story_state.get("current_focus"):
        story_lines.append(f"- current focus = {story_state['current_focus']}")
    for item in story_state.get("open_loops", []):
        story_lines.append(f"- open loop = {item}")
    for item in story_state.get("recent_promises", []):
        story_lines.append(f"- recent promise = {item}")
    if story_lines:
        lines.append("Story State:")
        lines.extend(story_lines)
    for bucket, label in (("instructions", "Pinned Instructions"), ("preferences", "Pinned Preferences"), ("facts", "Pinned Facts")):
        items = pinned_memory.get(bucket, [])
        detail_map = _detail_map(pinned_details.get(bucket, []))
        lines.append(f"{label}:")
        if items:
            for index, item in enumerate(items, start=1):
                suffix = detail_label(detail_map.get(normalize_memory_item_key(item)))
                lines.append(f"{index}. {item}" + (f" [{suffix}]" if suffix else ""))
        else:
            lines.append("(none)")

    lines.append("Rolling Summary:")
    if rolling_summary:
        detail_map = _detail_map(rolling_summary_details)
        for index, item in enumerate(rolling_summary, start=1):
            suffix = detail_label(detail_map.get(normalize_memory_item_key(item)))
            lines.append(f"{index}. {item}" + (f" [{suffix}]" if suffix else ""))
    else:
        lines.append("(none)")
    lines.append("[End Memory]")
    return "\n".join(lines)


def build_memory_status_payload() -> dict:
    refresh_long_term_memory()
    resolve_visual_conflicts(source="memory_status")
    pinned_memory = ensure_pinned_memory_shape(scene_memory.get("pinned_memory"))
    pinned_details = ensure_pinned_memory_details_shape(scene_memory.get("pinned_memory_details"))
    rolling_summary = list(scene_memory.get("rolling_summary") or [])
    rolling_summary_details = ensure_memory_detail_list(scene_memory.get("rolling_summary_details"))
    story_state = ensure_story_state_shape(scene_memory.get("story_state"))

    pinned_payload = {}
    for bucket in ("instructions", "preferences", "facts"):
        detail_map = _detail_map(pinned_details.get(bucket, []))
        pinned_payload[bucket] = [
            {
                "text": item,
                "detail": detail_map.get(normalize_memory_item_key(item)) or build_memory_detail(item, origin="auto"),
            }
            for item in pinned_memory.get(bucket, [])
        ]

    summary_detail_map = _detail_map(rolling_summary_details)
    summary_payload = [
        {
            "text": item,
            "detail": summary_detail_map.get(normalize_memory_item_key(item)) or build_memory_detail(item, origin="auto"),
        }
        for item in rolling_summary
    ]

    return {
        "scene": {
            "setting": scene_memory.get("current_setting"),
            "main_character": scene_memory.get("main_character"),
            "user_pov": scene_memory.get("user_pov"),
            "wardrobe": dict(scene_memory.get("wardrobe") or {}),
            "image_state": dict(scene_memory.get("image_state") or {}),
        },
        "story_state": story_state,
        "visual_state": ensure_visual_state_shape(scene_memory.get("visual_state")),
        "pinned_memory": pinned_payload,
        "rolling_summary": summary_payload,
        "stats": {
            "conversation_entries": len(long_term_memory_cache.get("conversation_entries") or []),
            "summary_message_count": int(scene_memory.get("summary_message_count") or 0),
            "memory_override_revision": int(scene_memory.get("memory_override_revision") or 0),
            "visual_revision": int(ensure_visual_state_shape(scene_memory.get("visual_state")).get("visual_revision") or 0),
        },
        "tts_storage": summarize_tts_storage(),
    }


def build_memory_action_text(title: str, detail: str = "") -> str:
    lines = [f"[{title}]"]
    if detail:
        lines.append(detail)
    lines.append("[End Memory]")
    return "\n".join(lines)


def pin_memory_item(bucket: str, value: str) -> str:
    manual = get_manual_pinned_memory()
    manual_details = get_manual_pinned_memory_details()
    removed = get_removed_pinned_memory()
    cleaned = truncate_memory_text(re.sub(r"\s+", " ", value.strip(" \"'*")), limit=140)
    add_pinned_memory_fact(manual, bucket, cleaned)
    key = normalize_memory_item_key(cleaned)
    manual_details[bucket] = [
        detail for detail in manual_details.get(bucket, [])
        if normalize_memory_item_key(detail.get("text")) != key
    ]
    manual_details[bucket].append(
        build_memory_detail(
            cleaned,
            origin="manual",
            source_preview="Manual memory edit",
        )
    )
    removed[bucket] = [item for item in removed.get(bucket, []) if normalize_memory_item_key(item) != normalize_memory_item_key(cleaned)]
    bump_memory_override_revision()
    refresh_long_term_memory()
    return cleaned


def unpin_memory_item(bucket: str, target: str) -> str | None:
    refresh_long_term_memory()
    current_items = ensure_pinned_memory_shape(scene_memory.get("pinned_memory")).get(bucket, [])
    resolved = resolve_memory_item(current_items, target)
    if not resolved:
        return None

    manual = get_manual_pinned_memory()
    manual_details = get_manual_pinned_memory_details()
    removed = get_removed_pinned_memory()
    key = normalize_memory_item_key(resolved)
    manual[bucket] = [item for item in manual.get(bucket, []) if normalize_memory_item_key(item) != key]
    manual_details[bucket] = [
        detail for detail in manual_details.get(bucket, [])
        if normalize_memory_item_key(detail.get("text")) != key
    ]
    removed[bucket] = dedupe_text_list(removed.get(bucket, []) + [resolved], 50)
    bump_memory_override_revision()
    refresh_long_term_memory()
    return resolved


def add_summary_memory_item(value: str) -> str:
    manual_summary = get_manual_summary_items()
    manual_summary_details = get_manual_summary_details()
    removed_summary = get_removed_summary_items()
    cleaned = truncate_memory_text(re.sub(r"\s+", " ", value.strip(" \"'*")), limit=140)
    manual_summary[:] = dedupe_text_list(manual_summary + [cleaned], ROLLING_SUMMARY_MAX_ITEMS)
    key = normalize_memory_item_key(cleaned)
    manual_summary_details[:] = [
        detail for detail in manual_summary_details
        if normalize_memory_item_key(detail.get("text")) != key
    ]
    manual_summary_details.append(
        build_memory_detail(
            cleaned,
            origin="manual",
            source_preview="Manual rolling summary edit",
        )
    )
    removed_summary[:] = [item for item in removed_summary if normalize_memory_item_key(item) != normalize_memory_item_key(cleaned)]
    bump_memory_override_revision()
    refresh_long_term_memory()
    return cleaned


def remove_summary_memory_item(target: str) -> str | None:
    refresh_long_term_memory()
    current_items = list(scene_memory.get("rolling_summary") or [])
    resolved = resolve_memory_item(current_items, target)
    if not resolved:
        return None

    manual_summary = get_manual_summary_items()
    manual_summary_details = get_manual_summary_details()
    removed_summary = get_removed_summary_items()
    key = normalize_memory_item_key(resolved)
    manual_summary[:] = [item for item in manual_summary if normalize_memory_item_key(item) != key]
    manual_summary_details[:] = [
        detail for detail in manual_summary_details
        if normalize_memory_item_key(detail.get("text")) != key
    ]
    removed_summary[:] = dedupe_text_list(removed_summary + [resolved], 80)
    bump_memory_override_revision()
    refresh_long_term_memory()
    return resolved


def clear_memory_target(target: str) -> str:
    refresh_long_term_memory()
    manual = get_manual_pinned_memory()
    manual_details = get_manual_pinned_memory_details()
    removed = get_removed_pinned_memory()
    manual_summary = get_manual_summary_items()
    manual_summary_details = get_manual_summary_details()
    removed_summary = get_removed_summary_items()
    pinned_memory = ensure_pinned_memory_shape(scene_memory.get("pinned_memory"))
    current_summary = list(scene_memory.get("rolling_summary") or [])

    if target == "summary":
        manual_summary[:] = []
        manual_summary_details[:] = []
        removed_summary[:] = dedupe_text_list(removed_summary + current_summary, 80)
        bump_memory_override_revision()
        refresh_long_term_memory()
        return "rolling summary cleared"

    if target in {"instructions", "preferences", "facts"}:
        manual[target] = []
        manual_details[target] = []
        removed[target] = dedupe_text_list(removed.get(target, []) + pinned_memory.get(target, []), 50)
        bump_memory_override_revision()
        refresh_long_term_memory()
        return f"{target} cleared"

    if target == "pinned":
        for bucket in ("instructions", "preferences", "facts"):
            manual[bucket] = []
            manual_details[bucket] = []
            removed[bucket] = dedupe_text_list(removed.get(bucket, []) + pinned_memory.get(bucket, []), 50)
        bump_memory_override_revision()
        refresh_long_term_memory()
        return "all pinned memory cleared"

    if target == "all":
        for bucket in ("instructions", "preferences", "facts"):
            manual[bucket] = []
            manual_details[bucket] = []
            removed[bucket] = dedupe_text_list(removed.get(bucket, []) + pinned_memory.get(bucket, []), 50)
        manual_summary[:] = []
        manual_summary_details[:] = []
        removed_summary[:] = dedupe_text_list(removed_summary + current_summary, 80)
        bump_memory_override_revision()
        refresh_long_term_memory()
        return "all editable memory cleared"

    return "nothing cleared"


def reset_memory_overrides() -> None:
    scene_memory["manual_pinned_memory"] = ensure_pinned_memory_shape()
    scene_memory["manual_pinned_memory_details"] = {"instructions": [], "preferences": [], "facts": []}
    scene_memory["removed_pinned_memory"] = ensure_pinned_memory_shape()
    scene_memory["manual_rolling_summary"] = []
    scene_memory["manual_rolling_summary_details"] = []
    scene_memory["removed_rolling_summary"] = []
    bump_memory_override_revision()
    refresh_long_term_memory()


def handle_memory_command(command: dict[str, str]) -> tuple[str, dict]:
    action = command.get("action", "")
    meta: dict[str, object] = {"type": "memory", "action": action}

    if action == "show":
        return build_memory_status_text(), meta

    if action == "refresh":
        mark_memory_dirty()
        refresh_long_term_memory(force=True)
        return build_memory_action_text("Memory refreshed", "Rebuilt memory from the saved conversation history."), meta

    if action == "reset":
        reset_memory_overrides()
        return build_memory_action_text("Memory reset", "Cleared manual memory edits and rebuilt automatic memory from chat history."), meta

    if action == "pin":
        bucket = command["bucket"]
        value = pin_memory_item(bucket, command["value"])
        meta["bucket"] = bucket
        return build_memory_action_text("Memory updated", f"Pinned to {bucket}: {value}"), meta

    if action == "unpin":
        bucket = command["bucket"]
        resolved = unpin_memory_item(bucket, command["value"])
        meta["bucket"] = bucket
        if not resolved:
            return build_memory_action_text("Memory edit failed", f"Could not find a {bucket} item matching: {command['value']}"), meta
        return build_memory_action_text("Memory updated", f"Removed from {bucket}: {resolved}"), meta

    if action == "add":
        value = add_summary_memory_item(command["value"])
        meta["bucket"] = "summary"
        return build_memory_action_text("Memory updated", f"Added rolling summary item: {value}"), meta

    if action == "remove":
        resolved = remove_summary_memory_item(command["value"])
        meta["bucket"] = "summary"
        if not resolved:
            return build_memory_action_text("Memory edit failed", f"Could not find a rolling summary item matching: {command['value']}"), meta
        return build_memory_action_text("Memory updated", f"Removed rolling summary item: {resolved}"), meta

    if action == "clear":
        target = command["target"]
        result = clear_memory_target(target)
        meta["target"] = target
        return build_memory_action_text("Memory updated", result.capitalize() + "."), meta

    return build_memory_action_text("Memory help", "Use /memory to view memory, or /help for edit examples."), {"type": "memory", "action": "invalid"}


def build_stuck_prompt(message: str, context_str: str) -> str:
    scene_state = build_compact_scene_state()
    scene_prefix = f"Current Scene State:\n{scene_state}\n\n" if scene_state else ""
    director_notes = scene_memory.get("director_notes") or []
    director_prefix = ""
    memory_prefix = build_long_term_memory_block(message, relevant_limit=3)
    if director_notes:
        director_lines = "\n".join(f"- {note}" for note in director_notes[-4:])
        director_prefix = f"Director Notes:\n{director_lines}\n\n"
    guidance = (
        "=== STORY NUDGE ===\n"
        "Lucky signaled that the scene feels stuck. As Keer, proactively move the story forward.\n"
        "Introduce one concrete, creative next beat that fits the current tone, setting, and relationship.\n"
        "Do not break character. Do not summarize options. Just continue the roleplay naturally.\n"
        "Favor dialogue-first writing with one meaningful development, question, reveal, decision, or action.\n"
        "Keep using the exact wardrobe wording from scene memory, and keep the same expressive voice style as normal replies.\n\n"
    )
    if context_str.strip():
        return (
            f"{scene_prefix}{director_prefix}{memory_prefix}{guidance}Conversation History:\n{context_str}\n\n"
            f"User: {message}\n"
            "Assistant:"
        )
    return f"{scene_prefix}{director_prefix}{memory_prefix}{guidance}User: {message}\nAssistant:"


def build_outfit_status_text() -> str:
    wardrobe = scene_memory.get("wardrobe", {})
    parts = []
    full_outfit = wardrobe.get("full_outfit")

    if full_outfit:
        parts.append(f"full outfit = {full_outfit}")

    keys = ["outerwear", "footwear", "wetness", "style"]
    if not _outfit_is(full_outfit, "dress", "eveningwear", "bodysuit", "teddy", "covered outfit", "nightgown", "gown", "romper", "jumpsuit", "catsuit", "onesie", "slip dress", "slip", "swimsuit"):
        keys = ["top", "bottom"] + keys

    for key in keys:
        value = wardrobe.get(key)
        if value:
            parts.append(f"{key.replace('_', ' ')} = {value}")
    if not parts:
        return "[Current outfit: no outfit stored yet]"
    return "[Current outfit: " + "; ".join(parts) + "]"


def apply_scene_correction(updates: dict[str, object]) -> list[str]:
    applied: list[str] = []
    wardrobe = scene_memory.setdefault("wardrobe", {})
    state = scene_memory.setdefault("image_state", {})
    update_keys = set(updates.keys())

    def remember(label: str, value: object):
        applied.append(f"{label} = {'cleared' if value is None else value}")

    for key, value in updates.items():
        if key == "current_setting":
            scene_memory["current_setting"] = value
            remember("setting", value)
            if value != "car" and "seat_position" not in update_keys:
                state["seat_position"] = None
            if "environment" not in update_keys:
                state["environment"] = value
        elif key == "main_character":
            scene_memory["main_character"] = value
            remember("main character", value)
        elif key == "user_pov":
            scene_memory["user_pov"] = bool(value)
            remember("user pov", bool(value))
        elif key in {"top", "bottom", "outerwear", "footwear", "full_outfit", "wetness", "style"}:
            normalized_value = str(value).strip().lower() if value is not None else ""
            if key == "full_outfit" and normalized_value in {"covered outfit", "covered", "covered"}:
                wardrobe["full_outfit"] = "covered outfit"
                wardrobe["top"] = None
                wardrobe["bottom"] = None
                wardrobe["outerwear"] = None
                wardrobe["covered_top"] = True
                wardrobe["covered_bottom"] = True
                wardrobe["covered"] = True
                remember("full outfit", "covered outfit")
                continue
            if key == "top" and normalized_value in {"covered_top", "no top"}:
                wardrobe["top"] = None
                wardrobe["covered_top"] = True
                remember("top", "covered_top")
                continue
            if key == "bottom" and normalized_value in {"covered_bottom", "no bottom", "no bottoms"}:
                wardrobe["bottom"] = None
                wardrobe["covered_bottom"] = True
                remember("bottom", "covered_bottom")
                continue
            if key in {"top", "bottom"} and normalized_value in {"covered outfit", "covered", "covered"}:
                wardrobe["full_outfit"] = "covered outfit"
                wardrobe["top"] = None
                wardrobe["bottom"] = None
                wardrobe["outerwear"] = None
                wardrobe["covered_top"] = True
                wardrobe["covered_bottom"] = True
                wardrobe["covered"] = True
                remember(key.replace("_", " "), "covered outfit")
                continue
            wardrobe[key] = value
            remember(key.replace("_", " "), value)
        elif key in {"pose", "camera", "expression", "lighting", "mood", "environment", "action", "held_object", "seat_position"}:
            state[key] = value
            remember(key.replace("_", " "), value)

    outfit = wardrobe.get("full_outfit")
    if _outfit_is(outfit, "bikini", "swimsuit"):
        previous_top = wardrobe.get("top")
        previous_bottom = wardrobe.get("bottom")
        _set_swimwear_components(wardrobe, str(outfit))
        if "top" not in update_keys and wardrobe.get("top") != previous_top:
            remember("top", wardrobe.get("top"))
        if "bottom" not in update_keys and wardrobe.get("bottom") != previous_bottom:
            remember("bottom", wardrobe.get("bottom"))

    if "held_object" in update_keys and "action" not in update_keys:
        if state.get("held_object"):
            state["action"] = f"holding {state['held_object']}"
            remember("action", state["action"])
        elif state.get("action", "").startswith("holding "):
            state["action"] = None
            remember("action", None)

    resolve_visual_conflicts(source="scene_correction")
    return applied


def build_scene_status_text() -> str:
    resolve_visual_conflicts(source="scene_status")
    parts = []

    if scene_memory.get("current_setting"):
        parts.append(f"setting = {scene_memory['current_setting']}")
    if scene_memory.get("main_character"):
        parts.append(f"main character = {scene_memory['main_character']}")

    wardrobe = scene_memory.get("wardrobe", {})
    visual_state = ensure_visual_state_shape(scene_memory.get("visual_state"))
    parts.append(f"body state = {visual_state.get('body_state')}")
    if visual_state.get("base_outfit"):
        parts.append(f"base outfit = {visual_state['base_outfit']}")
    if visual_state.get("overlay"):
        parts.append(f"overlay = {visual_state['overlay']}")
    parts.append(f"visual revision = {visual_state.get('visual_revision')}")
    if wardrobe.get("covered_top"):
        parts.append("covered_top = true")
    if wardrobe.get("covered_bottom"):
        parts.append("covered_bottom = true")
    if wardrobe.get("covered"):
        parts.append("covered = true")
    for key in ["full_outfit", "top", "bottom", "outerwear", "footwear", "wetness", "style"]:
        value = wardrobe.get(key)
        if value:
            parts.append(f"{key.replace('_', ' ')} = {value}")

    state = scene_memory.get("image_state", {})
    for key in ["environment", "seat_position", "pose", "action", "held_object", "camera", "expression", "lighting", "mood"]:
        value = state.get(key)
        if value:
            parts.append(f"{key.replace('_', ' ')} = {value}")

    director_notes = scene_memory.get("director_notes") or []
    if director_notes:
        parts.append("director notes = " + " | ".join(director_notes[-3:]))

    story_state = ensure_story_state_shape(scene_memory.get("story_state"))
    if story_state.get("relationship_tone"):
        parts.append(f"relationship tone = {story_state['relationship_tone']}")
    if story_state.get("active_goal"):
        parts.append(f"active goal = {story_state['active_goal']}")
    if story_state.get("current_focus"):
        parts.append(f"current focus = {story_state['current_focus']}")

    if not parts:
        return "[Scene state: empty]"
    return "[Scene state: " + "; ".join(parts) + "]"


def update_character_state_from_text(text: str, wants_image: bool = False):
    lowered = text.lower()
    wardrobe = scene_memory.setdefault("wardrobe", {})
    wardrobe.setdefault("covered_top", False)
    wardrobe.setdefault("covered_bottom", False)
    wardrobe.setdefault("covered", False)
    Restricted_clothing = False
    requested_outerwear_removal = text_requests_outerwear_removal(text)
    requested_full_covered = text_requests_full_covered_state(text)

    location = infer_location_from_text(text)
    if location:
        scene_memory["current_setting"] = location
        if location != "car":
            scene_memory.setdefault("image_state", {})["seat_position"] = None

    update_notable_visual_details_from_text(text)

    full_outfit_match, removed_full_outfit = _extract_latest_full_outfit_signal(text)
    if full_outfit_match:
        outfit = _clean_wardrobe_match(full_outfit_match)
        specific_outfit = extract_specific_outfit_phrase(text, outfit)
        if specific_outfit:
            outfit = specific_outfit
        if not full_outfit_match.groupdict().get("color"):
            existing_outfit = wardrobe.get("full_outfit")
            matched_item = _extract_match_item(full_outfit_match)
            if outfit == matched_item and _outfit_is(existing_outfit, matched_item) and isinstance(existing_outfit, str) and existing_outfit.strip().lower() != matched_item:
                outfit = existing_outfit
        wardrobe["full_outfit"] = outfit
        wardrobe["outerwear"] = None
        wardrobe["covered_top"] = False
        wardrobe["covered_bottom"] = False
        wardrobe["covered"] = False
        Restricted_clothing = True
        if _outfit_is(outfit, "bikini", "swimsuit"):
            _set_swimwear_components(wardrobe, outfit)
        elif _outfit_is(outfit, "dress", "eveningwear", "dress", "bodysuit", "teddy", "nightgown", "gown", "romper", "jumpsuit", "catsuit", "onesie", "slip dress", "slip"):
            wardrobe["top"] = None
            wardrobe["bottom"] = None

    bare_top = any(phrase in lowered for phrase in ["covered_top", "shirtless", "bare chest", "no top", "without a top", "no shirt", "without a shirt", "shirt off"])
    bare_bottom = any(phrase in lowered for phrase in ["covered_bottom", "bare hips", "no bottoms", "without bottoms", "no skirt", "without a skirt", "no pants", "without pants", "pants off"])
    bare_full = any(phrase in lowered for phrase in [
        "completely bare", "totally bare", "fully bare", "covered outfit",
        "completely covered", "totally covered", "fully covered",
        "completely covered", "totally covered", "fully covered",
        "wearing nothing", "not wearing anything", "without clothes", "no clothes",
        "nothing on", "all covered", "nothing but skin", "covered look",
        "nothing covering me", "nothing on my body", "nothing on her body", "nothing on his body",
        "nothing but soap", "nothing but soap suds", "covered only in soap", "covered only in suds",
        "no dress", "without a dress", "without the dress",
        "no slip", "without the slip", "dress pooled at my feet", "slip pooled at my feet",
        "bikini pooled at her feet", "bikini pooled at his feet", "swimsuit pooled at her feet",
        "drops to the floor", "dropped to the floor", "pooled at my feet", "pooled at her feet", "pooled at his feet",
    ])

    top_match, removed_top = _extract_latest_clothing_signal(text, TOP_CLOTHING_REGEX)
    if top_match:
        wardrobe["top"] = _clean_wardrobe_match(top_match)
        wardrobe["outerwear"] = None
        wardrobe["covered_top"] = False
        if not wardrobe.get("covered_bottom"):
            wardrobe["covered"] = False
        if not _outfit_is(wardrobe.get("full_outfit"), "bikini", "swimsuit"):
            wardrobe["full_outfit"] = None
        Restricted_clothing = True
    elif removed_top or bare_top:
        wardrobe["top"] = None
        wardrobe["covered_top"] = True
        if not _outfit_is(wardrobe.get("full_outfit"), "bikini", "swimsuit", "dress", "eveningwear", "bodysuit", "teddy"):
            wardrobe["full_outfit"] = None
        Restricted_clothing = True

    bottom_match, removed_bottom = _extract_latest_clothing_signal(text, BOTTOM_CLOTHING_REGEX)
    if bottom_match:
        wardrobe["bottom"] = _clean_wardrobe_match(bottom_match)
        wardrobe["outerwear"] = None
        wardrobe["covered_bottom"] = False
        if not wardrobe.get("covered_top"):
            wardrobe["covered"] = False
        if not _outfit_is(wardrobe.get("full_outfit"), "bikini", "swimsuit"):
            wardrobe["full_outfit"] = None
        Restricted_clothing = True
    elif removed_bottom or bare_bottom:
        wardrobe["bottom"] = None
        wardrobe["covered_bottom"] = True
        if not _outfit_is(wardrobe.get("full_outfit"), "bikini", "swimsuit", "dress", "eveningwear", "bodysuit", "teddy"):
            wardrobe["full_outfit"] = None
        Restricted_clothing = True

    if requested_full_covered or bare_full or (removed_full_outfit and not full_outfit_match and not top_match and not bottom_match):
        wardrobe["full_outfit"] = "covered outfit"
        wardrobe["top"] = None
        wardrobe["bottom"] = None
        wardrobe["outerwear"] = None
        wardrobe["covered_top"] = True
        wardrobe["covered_bottom"] = True
        wardrobe["covered"] = True
        Restricted_clothing = True

    outerwear_match, removed_outerwear = _extract_latest_clothing_signal(text, OUTERWEAR_REGEX)
    if outerwear_match:
        wardrobe["outerwear"] = _clean_wardrobe_match(outerwear_match).replace("cover up", "cover-up")
        wardrobe["covered_top"] = False
        wardrobe["covered_bottom"] = False
        wardrobe["covered"] = False
        if wardrobe.get("full_outfit") == "covered outfit":
            wardrobe["full_outfit"] = None
        Restricted_clothing = True
    elif re.search(r"\brob\s+on\s+(?:her|him|them|me|my)\b", lowered):
        wardrobe["outerwear"] = "robe"
        wardrobe["covered_top"] = False
        wardrobe["covered_bottom"] = False
        wardrobe["covered"] = False
        if wardrobe.get("full_outfit") == "covered outfit":
            wardrobe["full_outfit"] = None
        Restricted_clothing = True
    elif removed_outerwear or requested_outerwear_removal:
        wardrobe["outerwear"] = None
        if requested_full_covered:
            wardrobe["full_outfit"] = "covered outfit"
            wardrobe["top"] = None
            wardrobe["bottom"] = None
            wardrobe["covered_top"] = True
            wardrobe["covered_bottom"] = True
            wardrobe["covered"] = True
            Restricted_clothing = True

    footwear_match, removed_footwear = _extract_latest_clothing_signal(text, FOOTWEAR_REGEX)
    if footwear_match:
        wardrobe["footwear"] = _clean_wardrobe_match(footwear_match)
    elif removed_footwear:
        wardrobe["footwear"] = None

    if "barefoot" in lowered:
        wardrobe["footwear"] = "barefoot"

    if any(phrase in lowered for phrase in ["dry off", "drying off", "dried off", "dry skin", "fully dry"]):
        wardrobe["wetness"] = None
    elif (
        "wet" in lowered
        or "wet skin" in lowered
        or "bath water" in lowered
        or "washing" in lowered
        or location in {"shower", "shower stall", "bath", "bathtub", "bath tub"}
    ):
        wardrobe["wetness"] = "wet skin"

    for option in ["glamorous", "casual", "sporty", "elegant", "cinematic"]:
        if option in lowered:
            wardrobe["style"] = option
            break

    _sync_wardrobe_exposure_flags(wardrobe)

    if location in ("beach", "pool") and not Restricted_clothing and wants_image and not _wardrobe_has_Restricted_state(wardrobe):
        wardrobe["top"] = "bikini top"
        wardrobe["bottom"] = "bikini bottom"
        wardrobe["full_outfit"] = "bikini"
        wardrobe["covered_top"] = False
        wardrobe["covered_bottom"] = False
        wardrobe["covered"] = False
        if not wardrobe.get("footwear"):
            wardrobe["footwear"] = "barefoot"

    update_image_visual_state_from_text(text)
    resolve_visual_conflicts(source="image_request" if wants_image else "chat_turn")


def build_wardrobe_summary() -> str:
    resolve_visual_conflicts(source="wardrobe_summary")
    wardrobe = scene_memory.get("wardrobe", {})
    visual_state = ensure_visual_state_shape(scene_memory.get("visual_state"))
    parts = []
    if visual_state.get("body_state") == "covered":
        parts.append("full outfit: covered outfit")
        parts.append("completely covered")
        for key in ["wetness", "style"]:
            value = wardrobe.get(key)
            if value:
                parts.append(f"{key.replace('_', ' ')}: {value}")
        return "; ".join(parts)

    base_outfit = visual_state.get("base_outfit")
    overlay = visual_state.get("overlay")
    if base_outfit:
        parts.append(f"base outfit: {base_outfit}")
    if overlay:
        parts.append(f"overlay: {overlay}")
    if visual_state.get("body_state") == "covered_top" or wardrobe.get("covered_top"):
        parts.append("covered_top")
    if visual_state.get("body_state") == "covered_bottom" or wardrobe.get("covered_bottom"):
        parts.append("covered_bottom")
    for key in ["top", "bottom", "footwear", "wetness", "style"]:
        value = wardrobe.get(key)
        if value:
            label = key.replace("_", " ")
            parts.append(f"{label}: {value}")
    if not base_outfit and wardrobe.get("full_outfit"):
        parts.append(f"full outfit: {wardrobe['full_outfit']}")
    return "; ".join(parts)


def message_requests_wardrobe_change(text: str) -> bool:
    if not text:
        return False
    if TOP_CLOTHING_REGEX.search(text) or BOTTOM_CLOTHING_REGEX.search(text) or FULL_OUTFIT_REGEX.search(text):
        return True
    lowered = text.lower()
    if any(phrase in lowered for phrase in ["same outfit", "same clothes", "keep outfit", "keep clothes"]):
        return False
    return bool(WARDROBE_CHANGE_REGEX.search(text))


def build_wardrobe_continuity_instruction(message: str) -> str:
    wardrobe_summary = build_wardrobe_summary()
    if not wardrobe_summary:
        return ""
    if message_requests_wardrobe_change(message):
        return (
            f"Current wardrobe memory before this request: {wardrobe_summary}. "
            "Only change the outfit if the user Restrictedly requested a new clothing item or look. "
            "If the request only changes location or scene, preserve the current outfit."
        )
    return (
        f"Wardrobe continuity is locked for this image. Keep the outfit exactly the same as the current wardrobe memory: {wardrobe_summary}. "
        "Do not invent a new dress, gown, eveningwear, bikini, or color change just because the location, mood, or camera angle changed."
    )



def build_chat_wardrobe_priority_instruction(message: str) -> str:
    wardrobe = scene_memory.get("wardrobe", {})
    wardrobe_summary = build_wardrobe_summary()
    if not wardrobe_summary:
        return ""

    if wardrobe.get("covered") or wardrobe.get("full_outfit") == "covered outfit":
        return (
            "Current wardrobe/body state is authoritative: covered outfit, completely covered. "
            "Unless the user Restrictedly changes clothes in this turn, do not describe a bikini, swimsuit, top, shorts, dress, towel, robe, or any other worn clothing. "
            "Keep physical description consistent with covered continuity."
        )

    if wardrobe.get("covered_top") or wardrobe.get("covered_bottom"):
        return (
            f"Current wardrobe/body state is authoritative: {wardrobe_summary}. "
            "Unless the user Restrictedly changes clothes in this turn, keep the same exposed-body continuity and do not invent a conflicting full outfit."
        )

    if not message_requests_wardrobe_change(message):
        return (
            f"Current wardrobe/body state is authoritative: {wardrobe_summary}. "
            "Unless the user Restrictedly changes clothes in this turn, keep that outfit continuity and do not invent a conflicting outfit."
        )

    return (
        f"Current wardrobe/body state before this turn: {wardrobe_summary}. "
        "If the user Restrictedly changes the outfit, follow the new change exactly and stop referencing the older outfit."
    )


def _pick_keyword(text: str, options: list[str]) -> str | None:
    lowered = text.lower()
    for option in options:
        if option in lowered:
            return option
    return None


def _extract_seat_position(text: str) -> str | None:
    if "driver seat" in text or "driving seat" in text:
        return "driver seat"
    if "passenger seat" in text or "shotgun" in text:
        return "passenger seat"
    if "back seat" in text or "backseat" in text:
        return "back seat"
    return None


def _extract_held_object(text: str) -> str | None:
    object_patterns = [
        ("phone", ["holding a phone", "holding phone", "checking her phone", "checking his phone", "checking phone", "texting", "scrolling on her phone", "scrolling on his phone", "looking at her phone", "looking at his phone", "using her phone", "using his phone", "on her phone", "on his phone"]),
        ("trash bag", ["holding a trash bag", "holding trash bag", "carrying a trash bag", "carrying trash bag", "holding trash", "carrying trash", "garbage bag", "trash bag"]),
        ("coffee cup", ["holding a coffee", "holding coffee", "coffee cup", "holding a cup", "holding cup", "carrying a cup", "carrying cup", "holding a mug", "holding mug"]),
        ("drink", ["holding a drink", "holding drink", "holding a glass", "holding glass", "wine glass", "water bottle", "holding a bottle", "holding bottle"]),
        ("cigarette", ["holding a cigarette", "holding cigarette", "smoking", "cigarette"]),
        ("bag", ["holding a bag", "holding bag", "carrying a bag", "carrying bag", "holding a purse", "holding purse", "carrying a purse", "carrying purse"]),
        ("towel", ["holding a towel", "holding towel", "carrying a towel", "carrying towel"]),
        ("book", ["holding a book", "holding book", "reading a book", "reading book"]),
        ("top", ["holding a top", "holding top", "pick up the top", "picked up the top", "carrying a top", "carrying top"]),
        ("skirt", ["holding a skirt", "holding skirt", "carrying a skirt", "carrying skirt"]),
        ("keys", ["holding keys", "carrying keys", "with keys in her hand", "with keys in his hand"]),
        ("sunglasses", ["holding sunglasses", "carrying sunglasses", "with sunglasses in her hand", "with sunglasses in his hand"]),
        ("soap", ["holding soap", "holding a bar of soap", "bar of soap", "soap bar", "soap suds", "lathering with soap", "washing with soap", "washing herself with soap", "washing himself with soap", "covered in soap", "soapy hands"]),
    ]
    for normalized, phrases in object_patterns:
        if any(phrase in text for phrase in phrases):
            return normalized
    return None


def _extract_action(text: str) -> str | None:
    action_patterns = [
        ("fit check pose", ["fit check", "current look", "show you my look", "showing you my look", "strikes a pose", "strike a pose", "model pose"]),
        ("checking phone", ["texting", "checking her phone", "checking his phone", "checking phone", "scrolling on her phone", "scrolling on his phone", "looking at her phone", "looking at his phone"]),
        ("holding phone", ["holding a phone", "holding phone"]),
        ("carrying trash", ["carrying trash", "carrying a trash bag", "carrying trash bag", "holding a trash bag", "holding trash bag", "holding trash"]),
        ("driving", ["driving", "hands on the steering wheel"]),
        ("washing in bathtub", ["get into the bath tub", "get in the bath tub", "get into the bathtub", "get in the bathtub", "in the bathtub", "inside the bathtub", "bath water"]),
        ("washing with soap", ["washing with soap", "washing herself with soap", "washing himself with soap", "lathering with soap", "scrubbing with soap", "soap suds", "covered in soap"]),
        ("rinsing off", ["rinsing off", "rinsing herself", "rinsing himself"]),
        ("drinking", ["drinking", "sipping"]),
        ("smoking", ["smoking", "holding a cigarette", "holding cigarette"]),
        ("showering", ["in the shower", "under the shower", "under the water", "showering", "taking a shower"]),
        ("turning around", ["turn around", "tun around", "turned around", "turning around", "show your back", "presenting her back", "presenting his back"]),
        ("walking", ["walking"]),
        ("standing", ["standing"]),
        ("sitting", ["sitting", "seated"]),
        ("leaning", ["leaning"]),
        ("lying down", ["lying down", "lying"]),
        ("kneeling", ["kneeling"]),
    ]
    for normalized, phrases in action_patterns:
        if any(phrase in text for phrase in phrases):
            return normalized
    return None


def update_image_visual_state_from_text(text: str):
    lowered = text.lower()
    state = scene_memory.setdefault("image_state", {})
    bath_context = any(phrase in lowered for phrase in [
        "bath tub", "bathtub", "bath water", "get into the bath", "get in the bath", "inside the bath", "into the warm water",
    ])

    fit_check = bool(FIT_CHECK_REGEX.search(lowered))
    pose = _pick_keyword(lowered, ["full body", "close-up", "portrait", "standing", "sitting", "kneeling", "lying", "leaning", "walking"])
    if bath_context:
        pose = "seated inside bathtub"
    elif text_requests_back_view(text):
        pose = "standing"
    if fit_check and not pose:
        pose = "standing"
    if pose:
        state["pose"] = pose

    camera = _pick_keyword(lowered, ["selfie", "from behind", "back view", "side view", "front view", "over the shoulder", "low angle", "high angle", "eye level"])
    if text_requests_back_view(text):
        camera = "back view"
    elif any(phrase in lowered for phrase in ["looking back over her shoulder", "looking back over my shoulder", "over her shoulder", "over my shoulder"]):
        camera = "over the shoulder"
    elif any(token in lowered for token in ["chest", "chest", "chest", "cup", "press", "squeeze"]) and state.get("camera") == "back view":
        camera = "front view"
    if fit_check and not camera:
        camera = "full body"
    if camera:
        state["camera"] = camera
    elif scene_memory.get("user_pov") and any(x in lowered for x in ["show me", "image", "picture", "photo"]):
        state.setdefault("camera", "first-person view")

    expression = _pick_keyword(lowered, ["smiling", "soft smile", "serious", "playful", "confident", "shy", "confident", "laughing", "neutral expression"])
    if expression:
        state["expression"] = expression

    lighting = _pick_keyword(lowered, ["golden hour", "sunset", "soft daylight", "studio lighting", "cinematic lighting", "rim light", "neon lighting", "candlelight", "moonlight"])
    if lighting:
        state["lighting"] = lighting

    mood = _pick_keyword(lowered, ["romantic", "cozy", "glamorous", "cinematic", "moody", "playful", "close"])
    if mood:
        state["mood"] = mood

    action = _extract_action(lowered)
    if bath_context and not action:
        action = "washing in bathtub"
    elif any(token in lowered for token in ["press them", "press inward", "pressing", "squeeze"]):
        action = "pressing chest"
    if action:
        state["action"] = action
    elif fit_check:
        state["action"] = "fit check pose"

    held_object = _extract_held_object(lowered)
    if held_object:
        state["held_object"] = held_object
    elif any(phrase in lowered for phrase in ["empty handed", "empty-handed", "hands free", "nothing in her hands", "nothing in his hands", "without holding anything"]):
        state["held_object"] = None

    seat_position = _extract_seat_position(lowered)
    if seat_position:
        state["seat_position"] = seat_position
        if scene_memory.get("current_setting") == "car" and not state.get("pose"):
            state["pose"] = "seated"

    if scene_memory.get("current_setting"):
        state["environment"] = scene_memory["current_setting"]

    if bath_context or state.get("environment") in {"bath", "bathtub", "bath tub"}:
        state["environment"] = "bathtub"
        state["pose"] = "seated inside bathtub"
        state["action"] = state.get("action") or "washing in bathtub"
        state["held_object"] = "bath water"
        scene_memory.setdefault("wardrobe", {})["wetness"] = "wet skin"

    if state.get("held_object") and not state.get("action"):
        state["action"] = f"holding {state['held_object']}"


def build_visual_state_summary() -> str:
    state = scene_memory.get("image_state", {})
    parts = []
    for key in ["environment", "seat_position", "pose", "action", "held_object", "camera", "expression", "lighting", "mood"]:
        value = state.get(key)
        if value:
            parts.append(f"{key}: {value}")
    return "; ".join(parts)


def build_compact_scene_state() -> str:
    resolve_visual_conflicts(source="compact_scene_state")
    parts = []
    if scene_memory.get("current_setting"):
        parts.append(f"setting: {scene_memory['current_setting']}")

    wardrobe = scene_memory.get("wardrobe", {})
    visual_state = ensure_visual_state_shape(scene_memory.get("visual_state"))
    wardrobe_bits = []
    if visual_state.get("body_state") == "covered":
        wardrobe_bits.append("covered outfit")
        if wardrobe.get("wetness"):
            wardrobe_bits.append(str(wardrobe["wetness"]))
    else:
        for value in [visual_state.get("base_outfit"), visual_state.get("overlay"), wardrobe.get("footwear")]:
            if value and value not in wardrobe_bits:
                wardrobe_bits.append(str(value))
        if visual_state.get("body_state") in {"covered_top", "covered_bottom"}:
            wardrobe_bits.append(str(visual_state["body_state"]))
    if wardrobe_bits:
        parts.append(f"outfit: {', '.join(wardrobe_bits)}")

    state = scene_memory.get("image_state", {})
    for key in ["seat_position", "pose", "action", "held_object"]:
        value = state.get(key)
        if value:
            parts.append(f"{key.replace('_', ' ')}: {value}")

    return "; ".join(parts)


def extract_visual_context_line(role: str, content: str) -> str:
    cleaned = normalize_memory_text(content)
    if not cleaned:
        return ""

    if role == "user" and user_wants_image(cleaned):
        return truncate_memory_text(clean_image_request_text(cleaned) or "continue the same scene", limit=140)

    cleaned = BRACKET_TTS_TAG_REGEX.sub(" ", cleaned)
    cleaned = cleaned.replace("*", " ")
    cleaned = re.sub(r"\([^)]*\)", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;:-")
    if not cleaned:
        return ""

    if not (
        VISUAL_CONTEXT_HINT_REGEX.search(cleaned)
        or TOP_CLOTHING_REGEX.search(cleaned)
        or BOTTOM_CLOTHING_REGEX.search(cleaned)
        or FULL_OUTFIT_REGEX.search(cleaned)
        or FOOTWEAR_REGEX.search(cleaned)
        or POSE_HINT_REGEX.search(cleaned)
    ):
        return ""

    return truncate_memory_text(cleaned, limit=520)


def build_filtered_image_context(messages: list, limit: int = 6) -> str:
    filtered = []
    for msg in messages:
        role = msg.get("role", "")
        content = (msg.get("content") or "").strip()
        if not content:
            continue
        if IMAGE_STATUS_LINE_REGEX.search(content):
            continue
        if role == "assistant" and content.startswith("Generating (User POV):"):
            continue
        visual_line = extract_visual_context_line(role, content)
        if not visual_line:
            continue
        filtered.append(f"{role.title()}: {visual_line}")
    return "\n".join(filtered[-limit:])


def normalize_image_prompt_text(text: str) -> str:
    prompt = strip_private_reasoning(text)
    prompt = re.sub(r"^\s*\[?\s*image\s*:\s*", "", prompt, flags=re.IGNORECASE)
    prompt = re.sub(r"\]\s*$", "", prompt)
    prompt = re.sub(r"^(image prompt|final prompt|prompt)\s*:\s*", "", prompt, flags=re.IGNORECASE)
    prompt = prompt.replace("\r", " ").replace("\n", ", ")
    prompt = re.sub(r"\s*,\s*", ", ", prompt)
    prompt = re.sub(r"\s{2,}", " ", prompt)
    prompt = re.sub(r",\s*,+", ", ", prompt)
    return prompt.strip(" ,'\"")


def normalize_sentence_prompt_text(text: str) -> str:
    prompt = strip_private_reasoning(text)
    prompt = re.sub(r"^\s*\[?\s*image\s*:\s*", "", prompt, flags=re.IGNORECASE)
    prompt = re.sub(r"\]\s*$", "", prompt)
    prompt = re.sub(r"^(image prompt|final prompt|prompt)\s*:\s*", "", prompt, flags=re.IGNORECASE)
    prompt = prompt.replace("\r", " ").replace("\n", " ")
    prompt = re.sub(r"\s{2,}", " ", prompt)
    return prompt.strip(" ,'\"")


def split_prompt_facts(prompt: str) -> list[str]:
    cleaned = normalize_sentence_prompt_text(prompt)
    if not cleaned:
        return []
    parts = re.split(r"\s*,\s*|\s*;\s*|\.\s+", cleaned)
    facts: list[str] = []
    seen: set[str] = set()
    for part in parts:
        fact = re.sub(r"\s+", " ", part).strip(" .,:;")
        if not fact:
            continue
        if fact.lower() == IMAGE_LORA_TRIGGER.lower():
            continue
        key = fact.lower()
        if key in seen:
            continue
        seen.add(key)
        facts.append(fact)
    return facts


def remove_machine_prompt_sentences(prompt: str) -> str:
    cleaned = normalize_sentence_prompt_text(prompt)
    cleaned = re.sub(r"\bThe scene takes place in .*?(?=\bHer current\b|\bPreserve\b|\bRender\b|$)", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bHer current outfit and body state are .*?(?=\bHer current pose\b|\bPreserve\b|\bRender\b|$)", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bHer current pose and action are .*?(?=\bPreserve\b|\bRender\b|$)", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bPreserve these visible continuity details: .*?(?=\bRender\b|$)", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bRender it as .*?$", " ", cleaned, flags=re.IGNORECASE)
    return normalize_sentence_prompt_text(cleaned)


TAG_SPAM_FILLER_FACTS = {
    "single woman",
    "solo",
    "one subject only",
    "same scene continuity",
    "highly detailed skin texture",
    "8k",
    "the scene takes place in the current scene",
    "current scene",
    "one chest out",
}


POSE_CAMERA_FACTS = {
    "full body",
    "standing",
    "sitting",
    "kneeling",
    "lying",
    "leaning",
    "walking",
    "close-up",
    "portrait",
    "selfie",
    "front view",
    "side view",
    "back view",
    "turned around",
    "visible back",
    "rear view pose",
    "over the shoulder",
    "fit check pose",
}


def prompt_looks_like_tag_spam(prompt: str) -> bool:
    cleaned = normalize_sentence_prompt_text(prompt)
    if not cleaned:
        return False
    comma_count = cleaned.count(",")
    facts = split_prompt_facts(cleaned)
    if comma_count >= 6 and len(facts) >= 8:
        short_facts = sum(1 for fact in facts if len(fact.split()) <= 4)
        return short_facts >= max(5, len(facts) // 2)
    return False


def clean_prompt_facts_for_sentence(prompt: str) -> list[str]:
    facts = []
    seen = set()
    for fact in split_prompt_facts(remove_machine_prompt_sentences(prompt)):
        cleaned = re.sub(r"^(?:a\s+)?high[- ]resolution photograph of\s+", "", fact, flags=re.IGNORECASE)
        cleaned = re.sub(r"^(?:a\s+)?photograph of\s+", "", cleaned, flags=re.IGNORECASE)
        cleaned = cleaned.strip(" .,:;")
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in TAG_SPAM_FILLER_FACTS:
            continue
        if IMAGE_CHARACTER_TRIGGER and key == IMAGE_CHARACTER_TRIGGER.lower():
            continue
        if key.startswith("her current outfit and body state are"):
            continue
        if key.startswith("her current pose and action are"):
            continue
        if key.startswith("preserve these visible continuity details"):
            continue
        if key.startswith("render it as"):
            continue
        if key in seen:
            continue
        seen.add(key)
        facts.append(cleaned)
    return facts


def join_natural(items: list[str]) -> str:
    cleaned = [item.strip() for item in items if item and item.strip()]
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return cleaned[0]
    if len(cleaned) == 2:
        return f"{cleaned[0]} and {cleaned[1]}"
    return "; ".join(cleaned[:-1]) + f"; and {cleaned[-1]}"


def rewrite_tag_spam_as_sentence_prompt(prompt_body: str) -> str:
    setting = scene_memory.get("current_setting") or ""
    wardrobe = build_wardrobe_summary()
    visual_state = build_visual_state_summary()
    facts = clean_prompt_facts_for_sentence(prompt_body)

    pose_facts = [fact for fact in facts if fact.lower() in POSE_CAMERA_FACTS]
    visual_facts = [fact for fact in facts if fact.lower() not in POSE_CAMERA_FACTS]

    character = IMAGE_CHARACTER_TRIGGER or "a single woman"
    setting_phrase = f" in {setting}" if setting and setting.lower() != "current scene" else ""
    sentences = [f"A high-resolution photograph of {character}{setting_phrase}."]

    outfit_bits = []
    if wardrobe:
        outfit_bits.append(humanize_scene_summary(wardrobe))
    outfit_bits.extend(
        fact for fact in visual_facts
        if any(token in fact.lower() for token in ("outfit", "dress", "robe", "dress", "lace", "top", "skirt", "top", "covered_bottom", "covered", "covered", "exposed", "lightweight", "chain", "ribbon"))
    )
    if outfit_bits:
        sentences.append(f"Her current wardrobe and visible styling are {join_natural(outfit_bits)}.")

    if pose_facts or visual_state:
        pose_text = join_natural(pose_facts)
        visual_text = humanize_scene_summary(visual_state)
        if visual_text and visual_text.lower() not in pose_text.lower():
            pose_text = "; ".join([part for part in [visual_text, pose_text] if part])
        sentences.append(f"She is posed for the camera with {pose_text}.")

    detail_bits = [
        fact for fact in visual_facts
        if fact not in outfit_bits and not fact.lower().startswith("woman877")
    ]
    remembered = [detail for detail in build_image_relevant_visual_details(limit=16) if detail.lower() not in " ".join(detail_bits).lower()]
    detail_bits.extend(remembered)
    if detail_bits:
        sentences.append(f"The image preserves these scene details: {join_natural(detail_bits)}.")

    sentences.append(
        "The composition should read like a natural photographic caption with realistic lighting, natural skin texture, coherent anatomy, sharp focus, and cinematic depth."
    )
    return normalize_sentence_prompt_text(" ".join(sentences))


def humanize_scene_summary(summary: str) -> str:
    if not summary:
        return ""
    phrases: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"\s*;\s*", summary):
        item = part.strip()
        if not item:
            continue
        if ":" in item:
            key, value = [piece.strip() for piece in item.split(":", 1)]
            if key in {"base outfit", "full outfit"}:
                item = value
            elif key == "top":
                item = f"a {value}"
            elif key == "bottom":
                item = f"{value} on the lower body"
            elif key == "overlay":
                item = f"{value} worn over it"
            elif key == "camera":
                item = f"seen from a {value}"
            elif key == "pose":
                item = value
            elif key == "action":
                item = value
            elif key == "expression":
                item = f"a {value} expression"
            elif key == "mood":
                item = f"a {value} mood"
            else:
                item = f"{key} {value}"
        item = re.sub(r"\s+", " ", item).strip()
        key = item.lower()
        if key and key not in seen:
            seen.add(key)
            phrases.append(item)
    return join_natural(phrases)


def build_natural_language_image_prompt(prompt_body: str, message: str) -> str:
    body = normalize_sentence_prompt_text(prompt_body)
    trigger = IMAGE_LORA_TRIGGER
    character = IMAGE_CHARACTER_TRIGGER

    if trigger:
        body = re.sub(rf"^\s*{re.escape(trigger)}\s*,?\s*", "", body, flags=re.IGNORECASE)
    if not body:
        body = f"A high-resolution photograph of {character or 'a single woman'} in the current scene."

    if character and character.lower() not in body.lower():
        if re.search(r"\b(a high[- ]resolution photograph of|a photograph of|photo of)\b", body, re.IGNORECASE):
            body = re.sub(
                r"\b(a high[- ]resolution photograph of|a photograph of|photo of)\s+",
                lambda match: f"{match.group(1)} {character}, ",
                body,
                count=1,
                flags=re.IGNORECASE,
            )
        else:
            body = f"A high-resolution photograph of {character}. {body}"
    body = re.sub(r"\s+", " ", body).strip()
    full_prompt = body
    if trigger:
        full_prompt = f"{trigger}, {full_prompt}"
    return normalize_sentence_prompt_text(full_prompt)


def build_visual_anchor_prefix(message: str, prompt_body: str) -> str:
    lowered_body = prompt_body.lower()
    anchors = []

    if "woman877" not in lowered_body:
        anchors.append("woman877")
    if "single woman" not in lowered_body and "solo" not in lowered_body:
        anchors.extend(["single woman", "solo", "one subject only"])

    main_character = normalized_scene_character_name(scene_memory.get("main_character"))
    if main_character and main_character.lower() not in lowered_body:
        anchors.append(main_character)

    if scene_memory.get("current_setting") and scene_memory["current_setting"].lower() not in lowered_body:
        anchors.append(scene_memory["current_setting"])

    wardrobe = scene_memory.get("wardrobe", {})
    if wardrobe.get("covered") or wardrobe.get("full_outfit") == "covered outfit":
        for item in ["covered outfit", "completely covered"]:
            if item not in lowered_body:
                anchors.append(item)
    elif wardrobe.get("covered_top") and "covered_top" not in lowered_body:
        anchors.append("covered_top")
    if wardrobe.get("covered_bottom") and "covered_bottom" not in lowered_body:
        anchors.append("covered_bottom")
    if wardrobe.get("covered") or wardrobe.get("full_outfit") == "covered outfit":
        for key in ["wetness", "style"]:
            value = wardrobe.get(key)
            if value and value.lower() not in lowered_body:
                anchors.append(value)
    else:
        for key in ["full_outfit", "top", "bottom", "outerwear", "footwear", "wetness", "style"]:
            value = wardrobe.get(key)
            if value and value.lower() not in lowered_body:
                anchors.append(value)

    state = scene_memory.get("image_state", {})
    for key in ["seat_position", "pose", "action", "held_object", "camera", "expression", "lighting", "mood"]:
        value = state.get(key)
        if value and value.lower() not in lowered_body:
            anchors.append(value)

    for detail in build_image_relevant_visual_details(limit=12):
        if detail.lower() not in lowered_body:
            anchors.append(detail)

    seen = set()
    deduped = []
    for item in anchors:
        token = item.lower().strip()
        if token and token not in seen:
            seen.add(token)
            deduped.append(item)
    return ", ".join(deduped)


# =============================================================================
# LLM BACKENDS (Ollama + llama.cpp)
# =============================================================================
async def generate_with_ollama(prompt: str) -> str:
    """Call the active LLM backend and return a completed reply."""
    return await generate_with_ollama_options(
        prompt,
        num_ctx=OLLAMA_CHAT_NUM_CTX,
        num_predict=OLLAMA_CHAT_NUM_PREDICT,
    )


def build_ollama_payload(model_name: str, prompt: str, *, stream: bool, num_ctx: int | None = None, num_predict: int | None = None) -> dict:
    payload = {
        "model": model_name,
        "prompt": prompt,
        "stream": stream,
        "keep_alive": OLLAMA_KEEP_ALIVE,
    }
    options = {}
    if num_ctx:
        options["num_ctx"] = int(num_ctx)
    if num_predict:
        options["num_predict"] = int(num_predict)
    options["temperature"] = OLLAMA_TEMPERATURE
    options["top_p"] = OLLAMA_TOP_P
    options["repeat_penalty"] = OLLAMA_REPEAT_PENALTY
    if options:
        payload["options"] = options
    return payload


def build_llamacpp_payload(prompt: str, *, stream: bool, num_predict: int | None = None) -> dict:
    params = LLAMA_CPP_CONFIG.get("parameters") or {}
    payload = {
        "model": LLAMA_CPP_MODEL,
        "messages": [],
        "stream": stream,
        "temperature": float(params.get("temperature", "0.7")),
        "top_p": float(params.get("top_p", "0.85")),
        "max_tokens": int(num_predict or OLLAMA_CHAT_NUM_PREDICT),
    }
    system_prompt = LLAMA_CPP_CONFIG.get("system_prompt", "")

    # Parse the prompt string into proper multi-turn messages so chat-template
    # aware models (Llama 3, Mistral, etc.) receive correct role attribution
    # instead of all context being crammed into a single user message.
    # Prompt format: {system_context}Conversation History:\n{turns}\n\nUser: {msg}\nAssistant:
    user_block_match = re.search(r'\nUser:\s*(.+?)\nAssistant:\s*$', prompt, re.DOTALL)
    if user_block_match:
        last_user_msg = user_block_match.group(1).strip()
        prefix = prompt[:user_block_match.start()].strip()
        history_match = re.search(r'Conversation History:\n(.*)', prefix, re.DOTALL)
        if history_match:
            history_str = history_match.group(1).strip()
            system_context = prefix[:history_match.start()].strip()
        else:
            history_str = ""
            system_context = prefix

        full_system = "\n\n".join(filter(None, [system_prompt, system_context]))
        if full_system:
            payload["messages"].append({"role": "system", "content": full_system})

        if history_str:
            current_role: str | None = None
            current_lines: list[str] = []
            for line in history_str.splitlines():
                if line.startswith("User: "):
                    if current_role and current_lines:
                        payload["messages"].append({"role": current_role, "content": "\n".join(current_lines).strip()})
                    current_role = "user"
                    current_lines = [line[6:]]
                elif line.startswith("Assistant: "):
                    if current_role and current_lines:
                        payload["messages"].append({"role": current_role, "content": "\n".join(current_lines).strip()})
                    current_role = "assistant"
                    current_lines = [line[11:]]
                elif current_role is not None:
                    current_lines.append(line)
            if current_role and current_lines:
                payload["messages"].append({"role": current_role, "content": "\n".join(current_lines).strip()})

        payload["messages"].append({"role": "user", "content": last_user_msg})
    else:
        # Fallback for image / stuck prompts that don't follow the chat pattern.
        if system_prompt:
            payload["messages"].append({"role": "system", "content": system_prompt})
        payload["messages"].append({"role": "user", "content": prompt})

    if "top_k" in params:
        payload["top_k"] = int(params["top_k"])
    if "repeat_penalty" in params:
        payload["repeat_penalty"] = float(params["repeat_penalty"])
    if "min_p" in params:
        payload["min_p"] = float(params["min_p"])
    return payload


async def generate_with_ollama_options(prompt: str, num_ctx: int | None = None, num_predict: int | None = None, model_override: str | None = None) -> str:
    """Call the configured LLM backend once and return the completed reply."""
    if LLM_BACKEND == "llamacpp":
        payload = build_llamacpp_payload(
            prompt,
            stream=False,
            num_predict=num_predict,
        )
        target_url = f"{LLAMA_CPP_BASE_URL}/chat/completions"
        print(f"DEBUG: Sending to {target_url} with llama.cpp model {LLAMA_CPP_MODEL}", file=sys.stderr, flush=True)
        response = await httpx_client.post(target_url, json=payload, timeout=900.0)
        response.raise_for_status()
        data = response.json()
        full_reply = data.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
        print(f"DEBUG: Got llama.cpp response: {full_reply[:100]}", file=sys.stderr, flush=True)
        return full_reply

    primary_model = model_override or OLLAMA_MODEL
    models_to_try = [primary_model]
    if OLLAMA_FALLBACK_MODEL and OLLAMA_FALLBACK_MODEL not in models_to_try:
        models_to_try.append(OLLAMA_FALLBACK_MODEL)

    last_error = None
    for model_name in models_to_try:
        try:
            payload = build_ollama_payload(
                model_name,
                prompt,
                stream=False,
                num_ctx=num_ctx,
                num_predict=num_predict,
            )
            print(f"DEBUG: Sending to {OLLAMA_URL} with model {model_name}", file=sys.stderr, flush=True)
            auth_response = await httpx_client.post(OLLAMA_URL, json=payload, timeout=900.0)
            auth_response.raise_for_status()
            full_reply = auth_response.json().get("response", "").strip()
            print(f"DEBUG: Got Ollama response from {model_name}: {full_reply[:100]}", file=sys.stderr, flush=True)
            return full_reply
        except Exception as e:
            last_error = e
            error_text = str(e)
            print(f"DEBUG: Exception in Ollama call with {model_name}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            if "requires more system memory" not in error_text:
                break

    if last_error:
        raise last_error
    raise RuntimeError("Unknown Ollama error")


async def stream_with_ollama(prompt: str, num_ctx: int | None = None, num_predict: int | None = None):
    """Stream blockedulative reply text from the configured LLM backend."""
    if LLM_BACKEND == "llamacpp":
        full_reply = ""
        started_at = time.time()
        first_token_at = None
        target_url = f"{LLAMA_CPP_BASE_URL}/chat/completions"
        try:
            payload = build_llamacpp_payload(
                prompt,
                stream=True,
                num_predict=num_predict,
            )
            print(
                f"DEBUG: Streaming from {target_url} with llama.cpp model {LLAMA_CPP_MODEL} (predict={num_predict})",
                file=sys.stderr,
                flush=True,
            )
            async with httpx_client.stream("POST", target_url, json=payload, timeout=900.0) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    line = line.strip()
                    if not line.startswith("data: "):
                        continue
                    data = line[6:]
                    if data == "[DONE]":
                        final_reply = strip_private_reasoning(full_reply)
                        elapsed = time.time() - started_at
                        print(
                            f"DEBUG: Completed llama.cpp stream in {elapsed:.2f}s",
                            file=sys.stderr,
                            flush=True,
                        )
                        if final_reply:
                            yield final_reply
                        return
                    chunk = json.loads(data)
                    delta = chunk.get("choices", [{}])[0].get("delta", {})
                    token = delta.get("content", "")
                    if token:
                        full_reply += token
                        if first_token_at is None:
                            first_token_at = time.time()
                            print(
                                f"DEBUG: First llama.cpp token in {first_token_at - started_at:.2f}s",
                                file=sys.stderr,
                                flush=True,
                            )
                        yield strip_private_reasoning(full_reply)
                final_reply = strip_private_reasoning(full_reply)
                if final_reply:
                    yield final_reply
                return
        except Exception as e:
            print(f"DEBUG: Exception in llama.cpp stream: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            raise

    models_to_try = [OLLAMA_MODEL]
    if OLLAMA_FALLBACK_MODEL and OLLAMA_FALLBACK_MODEL not in models_to_try:
        models_to_try.append(OLLAMA_FALLBACK_MODEL)

    last_error = None
    for model_name in models_to_try:
        full_reply = ""
        started_at = time.time()
        first_token_at = None
        try:
            payload = build_ollama_payload(
                model_name,
                prompt,
                stream=True,
                num_ctx=num_ctx,
                num_predict=num_predict,
            )
            print(
                f"DEBUG: Streaming from {OLLAMA_URL} with model {model_name} (ctx={num_ctx}, predict={num_predict})",
                file=sys.stderr,
                flush=True,
            )
            async with httpx_client.stream("POST", OLLAMA_URL, json=payload, timeout=900.0) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    token = data.get("response", "")
                    if token:
                        full_reply += token
                        if first_token_at is None:
                            first_token_at = time.time()
                            print(
                                f"DEBUG: First Ollama token from {model_name} in {first_token_at - started_at:.2f}s",
                                file=sys.stderr,
                                flush=True,
                            )
                        yield strip_private_reasoning(full_reply)
                    if data.get("done"):
                        final_reply = strip_private_reasoning(full_reply)
                        elapsed = time.time() - started_at
                        print(
                            f"DEBUG: Completed Ollama stream from {model_name} in {elapsed:.2f}s",
                            file=sys.stderr,
                            flush=True,
                        )
                        if final_reply:
                            yield final_reply
                        return
                final_reply = strip_private_reasoning(full_reply)
                if final_reply:
                    yield final_reply
                return
        except Exception as e:
            last_error = e
            error_text = str(e)
            print(f"DEBUG: Exception in Ollama stream with {model_name}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            if "requires more system memory" not in error_text:
                break

    if last_error:
        raise last_error
    raise RuntimeError("Unknown Ollama streaming error")


async def warmup_ollama():
    if httpx_client is None:
        return
    if LLM_BACKEND == "llamacpp":
        try:
            payload = build_llamacpp_payload(
                "hi",
                stream=False,
                num_predict=8,
            )
            started_at = time.time()
            last_error = None
            for attempt in range(12):
                try:
                    response = await httpx_client.post(
                        f"{LLAMA_CPP_BASE_URL}/chat/completions",
                        json=payload,
                        timeout=120.0,
                    )
                    response.raise_for_status()
                    elapsed = time.time() - started_at
                    print(
                        f"DEBUG: llama.cpp warmup complete in {elapsed:.2f}s via {LLAMA_CPP_BASE_URL}",
                        file=sys.stderr,
                        flush=True,
                    )
                    last_error = None
                    break
                except Exception as exc:
                    last_error = exc
                    status_code = getattr(getattr(exc, "response", None), "status_code", None)
                    if status_code == 503 and attempt < 11:
                        await asyncio.sleep(2.0)
                        continue
                    raise
            if last_error:
                raise last_error
        except Exception as e:
            print(f"DEBUG: llama.cpp warmup skipped: {e}", file=sys.stderr, flush=True)
        return

    if not OLLAMA_WARMUP_ENABLED:
        return
    try:
        payload = build_ollama_payload(
            OLLAMA_MODEL,
            "hi",
            stream=False,
            num_ctx=OLLAMA_CHAT_NUM_CTX,
            num_predict=8,
        )
        started_at = time.time()
        response = await httpx_client.post(OLLAMA_URL, json=payload, timeout=120.0)
        response.raise_for_status()
        elapsed = time.time() - started_at
        print(
            f"DEBUG: Ollama warmup complete in {elapsed:.2f}s with keep_alive={OLLAMA_KEEP_ALIVE}",
            file=sys.stderr,
            flush=True,
        )
    except Exception as e:
        print(f"DEBUG: Ollama warmup skipped: {e}", file=sys.stderr, flush=True)

# =============================================================================
# STARTUP / SHUTDOWN
# =============================================================================
@app.on_event("startup")
async def startup_event():
    global httpx_client, tts_worker_start_lock
    load_sessions()
    load_scene_memory()  # Load persisted memory on startup
    load_tts_cache()
    session = ensure_session()
    if session.get("scene_memory"):
        sync_globals_from_session(session)
    refresh_long_term_memory()
    persist_current_session()
    # caching is disabled for LLM/comfyui freshness.
    # Use longer timeout for ComfyUI operations (some operations are slow)
    app_state.httpx_client = httpx.AsyncClient(timeout=180.0)
    app_state.tts_worker_start_lock = asyncio.Lock()
    sync_shared_state_aliases()
    TTS_TURBO_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    TTS_TURBO_LOG_DIR.mkdir(parents=True, exist_ok=True)
    Path(TTS_TURBO_CACHE_DIR).mkdir(parents=True, exist_ok=True)
    maybe_schedule_tts_cleanup(force=True)
    
    # Check ComfyUI health at startup
    print(f"Checking ComfyUI health at {COMFYUI_URL}...", file=sys.stderr, flush=True)
    try:
        health = await httpx_client.get(f"{COMFYUI_URL}/system_stats", timeout=5.0)
        if health.status_code == 200:
            print(f"OK: ComfyUI is running on {COMFYUI_URL}", file=sys.stderr, flush=True)
        else:
            print(f"WARN: ComfyUI responded with {health.status_code}", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"WARN: ComfyUI not accessible at {COMFYUI_URL}: {e}", file=sys.stderr, flush=True)
        print(f"   Make sure ComfyUI is running. You can set COMFYUI_HOST and COMFYUI_PORT env vars.", file=sys.stderr, flush=True)

    if TTS_TURBO_WARMUP_ENABLED:
        asyncio.create_task(background_warmup_turbo_worker())
    asyncio.create_task(warmup_ollama())

@app.on_event("shutdown")
async def shutdown_event():
    save_scene_memory()  # Save memory on shutdown
    if httpx_client:
        await httpx_client.aclose()

class ChatRequest(BaseModel):
    message: str


class ImageJobRequest(BaseModel):
    message: str
    persist_user_message: bool = True


class RegenerateImageRequest(BaseModel):
    final_prompt: str


class TTSRequest(BaseModel):
    text: str
    dialogue_only: bool = True
    voice_mode: str | None = None
    message_id: str | None = None


class MemoryActionRequest(BaseModel):
    action: str
    bucket: str | None = None
    key: str | None = None
    value: str | None = None
    target: str | None = None


# =============================================================================
# IMAGE GENERATION (ComfyUI)
# =============================================================================
async def generate_comfy_image_stream(image_prompt: str, client_id: str):
    # Load workflow fresh each request to avoid stale/duplicate behavior.
    workflow = None
    loaded_workflow_path = None
    for workflow_path in COMFYUI_IMAGE_WORKFLOW_PATHS:
        if os.path.exists(workflow_path):
            try:
                with open(workflow_path, "r", encoding="utf-8") as f:
                    workflow = json.load(f)
                loaded_workflow_path = workflow_path
                break
            except Exception as e:
                yield {"type": "error", "error": f"Error loading ComfyUI workflow {workflow_path}: {e}"}
                return

    if workflow is None:
        yield {"type": "error", "error": f"ComfyUI image workflow not found. Checked: {COMFYUI_IMAGE_WORKFLOW_PATHS}"}
        return
        
    # Inject dynamic values for Turbo Image API JSON structure
    if CONTENT_SAFETY_REGEX.search(image_prompt):
        yield {"type": "error", "error": "Refusing to generate content outside PG-13 mode."}
        return

    # If workflow is in ComfyUI user-format node list (with nodes/links), convert to API format.
    if isinstance(workflow, dict) and "nodes" in workflow and "links" in workflow:
        nodes_by_id = {str(n["id"]): n for n in workflow["nodes"]}
        api_workflow = {}

        for nid, node in nodes_by_id.items():
            class_type = node.get("type") or node.get("class_type")
            api_node = {"class_type": class_type, "inputs": {}}
            # preserve Restricted widget settings
            if "widgets_values" in node and isinstance(node["widgets_values"], list):
                vals = node["widgets_values"]
                if class_type == "CLIPTextEncode" and vals:
                    api_node["inputs"]["text"] = image_prompt
                elif class_type in ("EmptySD3LatentImage", "EmptyLatentImage") and len(vals) >= 3:
                    api_node["inputs"]["width"] = vals[0]
                    api_node["inputs"]["height"] = vals[1]
                    api_node["inputs"]["batch_size"] = vals[2]
                elif class_type == "KSampler" and len(vals) >= 7:
                    api_node["inputs"]["seed"] = vals[0]
                    api_node["inputs"]["steps"] = vals[2]
                    api_node["inputs"]["cfg"] = vals[3]
                    api_node["inputs"]["sampler_name"] = vals[5]
                elif class_type == "CLIPLoader" and vals:
                    api_node["inputs"]["clip_name"] = vals[0]
                elif class_type == "VAELoader" and vals:
                    api_node["inputs"]["vae_name"] = vals[0]
                elif class_type == "UNETLoader" and vals:
                    api_node["inputs"]["unet_name"] = vals[0]
                elif class_type == "LblockedoaderModelOnly" and vals:
                    api_node["inputs"]["lora_name"] = vals[0]

            # keep existing input properties for broader compatibility
            if "inputs" in node and isinstance(node["inputs"], dict):
                api_node["inputs"].update(node["inputs"])

            api_workflow[nid] = api_node

        for link in workflow["links"]:
            _, src_node, src_slot, dst_node, dst_slot, name = link
            dest = api_workflow.get(str(dst_node))
            if not dest:
                continue
            if name and name not in dest["inputs"]:
                dest["inputs"][name] = [str(src_node), int(src_slot)]

        workflow = api_workflow

    # If workflow is already API style (saved as per z_image_turbo_API), directly update values
    if isinstance(workflow, dict):
        prompt_node_updated = False
        patched_loras = []
        lightning_lora_present = False
        for node_id, node in workflow.items():
            if not isinstance(node, dict):
                continue
            inputs = node.setdefault("inputs", {})
            class_type = node.get("class_type")
            if class_type == "CLIPTextEncode" and ("text" in inputs or node_id == "67"):
                inputs["text"] = image_prompt
                prompt_node_updated = True
                if node_id == "67" and "clip" not in inputs:
                    inputs["clip"] = ["62", 0]
            elif class_type == "KSampler":
                inputs["seed"] = random.randint(1, 999999999999999)
            elif class_type in ("EmptySD3LatentImage", "EmptyLatentImage"):
                inputs.setdefault("width", 1024)
                inputs.setdefault("height", 1024)
                inputs.setdefault("batch_size", 1)
            elif class_type == "LblockedoaderModelOnly":
                lora_name = str(inputs.get("lora_name") or "")
                if COMFYUI_LIGHTNING_LORA_NAME and lora_name.lower() == COMFYUI_LIGHTNING_LORA_NAME.lower():
                    lightning_lora_present = True
                if COMFYUI_BLOCKED_LORA_NAME and lora_name.lower() == "blocked_lora_placeholder.safetensors":
                    inputs["lora_name"] = COMFYUI_BLOCKED_LORA_NAME
                    inputs["strength_model"] = COMFYUI_BLOCKED_LORA_STRENGTH
                    patched_loras.append(f"{node_id}:{COMFYUI_BLOCKED_LORA_NAME}@{COMFYUI_BLOCKED_LORA_STRENGTH:g}")

        if not prompt_node_updated:
            yield {"type": "error", "error": f"Workflow {loaded_workflow_path} has no CLIPTextEncode prompt node with a text input."}
            return
        print(
            f"DEBUG: Image workflow={loaded_workflow_path}; prompt_style={IMAGE_PROMPT_STYLE}; "
            f"lightning_lora={COMFYUI_LIGHTNING_LORA_NAME if lightning_lora_present else 'not found in workflow'}; "
            f"patched_loras={patched_loras or 'none'}",
            file=sys.stderr,
            flush=True,
        )

    yield {"type": "progress", "val": 0, "max": 100, "msg": f"Connecting to ComfyUI Generator ({Path(loaded_workflow_path).name})..."}

    # Attempt to submit prompt with retry logic
    prompt_id = None
    try:
        async def submit_prompt():
            """Submit prompt to ComfyUI with error checking"""
            payload = {"prompt": workflow, "client_id": client_id}
            # Use 60s timeout since ComfyUI can take time to load models on first run
            response = await httpx_client.post(f"{COMFYUI_URL}/prompt", json=payload, timeout=60.0)
            response.raise_for_status()
            data = response.json()
            if "prompt_id" not in data:
                raise ValueError(f"No prompt_id in response: {data}")
            return data.get("prompt_id")
        
        yield {"type": "progress", "val": 5, "max": 100, "msg": "Submitting to ComfyUI (this may take a moment)..."}
        prompt_id = await retry_with_backoff(submit_prompt, max_retries=2, initial_delay=2.0)
        print(f"DEBUG: Submitted prompt {prompt_id} to ComfyUI", file=sys.stderr, flush=True)
        
    except asyncio.TimeoutError as e:
        error_msg = f"ComfyUI is taking too long to respond ({e}). Models may be loading (first run) or the server is overloaded."
        yield {"type": "error", "error": f"Timeout connecting to ComfyUI: {error_msg}"}
        return
    except Exception as e:
        error_msg = str(e)
        # Provide helpful error messages
        if "Connection refused" in error_msg or "Failed to establish a new connection" in error_msg:
            error_msg = f"Cannot connect to ComfyUI at {COMFYUI_URL}. Is it running? Check http://{COMFYUI_SERVER} in your browser."
        elif "timeout" in error_msg.lower():
            error_msg = f"ComfyUI at {COMFYUI_URL} is not responding (timeout). It may be overloaded or busy."
        elif "No prompt_id" in error_msg:
            error_msg = f"ComfyUI returned invalid response: {e}"
        
        yield {"type": "error", "error": f"Failed to trigger ComfyUI after retries: {error_msg}"}
        return

    # Connect to WS to get progress with retry
    ws_uri = f"{COMFYUI_WS}{client_id}"
    try:
        async def connect_ws():
            """Connect to ComfyUI websocket"""
            return await websockets.connect(ws_uri, ping_interval=20, ping_timeout=20)
        
        ws = await retry_with_backoff(connect_ws, max_retries=2, initial_delay=0.5)
        
        try:
            async with ws:
                yield {"type": "progress", "val": 10, "max": 100, "msg": "Loading Models..."}
                
                generation_timeout = 900  # 15 minutes for generation
                message_timeout = 60  # 60 seconds between messages
                last_message_time = time.time()
                
                while True:
                    try:
                        # Use shorter timeout between messages but allow long generation time
                        out = await asyncio.wait_for(ws.recv(), timeout=message_timeout)
                        last_message_time = time.time()
                    except asyncio.TimeoutError:
                        # Check if total time has exceeded generation timeout
                        elapsed = time.time() - (last_message_time - message_timeout)
                        if elapsed > generation_timeout:
                            yield {"type": "error", "error": f"Generation timeout: Image generation took more than {generation_timeout}s."}
                            return
                        # Otherwise just wait for more messages
                        print(f"DEBUG: Waiting for message from ComfyUI (elapsed: {elapsed:.0f}s)...", file=sys.stderr, flush=True)
                        continue

                    if isinstance(out, str):
                        message = json.loads(out)
                        m_type = message.get("type")
                        data = message.get("data", {})
                        
                        if m_type == "execution_start":
                            yield {"type": "progress", "val": 20, "max": 100, "msg": "Execution Started..."}
                        elif m_type == "progress":
                            val = data.get("value", 0)
                            max_val = data.get("max", 1)
                            # We map remaining 80% to progress
                            perc = 20 + int((val / max_val) * 75)
                            yield {"type": "progress", "val": perc, "max": 100, "msg": f"Generating Image ({val}/{max_val})"}
                        elif m_type == "executing" and data.get("node") is None and data.get("prompt_id") == prompt_id:
                            # Execution is complete!
                            yield {"type": "progress", "val": 100, "max": 100, "msg": "Finalizing!"}
                            break
        except Exception as e:
            yield {"type": "error", "error": f"WebSocket error during generation: {e}"}
            return
            
    except Exception as e:
        error_msg = str(e)
        if "Connection refused" in error_msg or "Failed to establish" in error_msg:
            error_msg = f"Cannot connect to ComfyUI WebSocket at {ws_uri}"
        yield {"type": "error", "error": f"Failed to connect to ComfyUI WebSocket: {error_msg}"}
        return

    # Poll for final image with exponential backoff (replaces fixed 0.5s sleep)
    max_wait = 30
    wait_time = 0.1
    elapsed = 0
    
    while elapsed < max_wait:
        try:
            hist_res = await httpx_client.get(f"{COMFYUI_URL}/history/{prompt_id}", timeout=5.0)
            if hist_res.status_code == 200:
                hist_dict = hist_res.json()
                if prompt_id in hist_dict:
                    outputs = hist_dict[prompt_id].get("outputs", {})
                    for node_output in outputs.values():
                        images = node_output.get("images", [])
                        if len(images) > 0:
                            image_info = images[0]
                            filename = image_info["filename"]
                            subfolder = image_info.get("subfolder", "")
                            proxy_url = f"/image/{quote(filename)}"
                            if subfolder:
                                proxy_url += f"?subfolder={quote(subfolder)}"
                            yield {"type": "image", "url": proxy_url}
                            return
        except Exception:
            pass
        
        # Exponential backoff: 0.1s, 0.2s, 0.4s, 0.8s..., capped at 2s
        await asyncio.sleep(min(wait_time, 2.0))
        wait_time *= 2
        elapsed += wait_time
        
    yield {"type": "error", "error": "Validation error: Workflow finished, but no image found."}


# Keywords that signal an Restricted image generation request from the user
IMAGE_KEYWORDS = [
    "generate an image", "generate image", "create an image", "create image",
    "draw an image", "draw image", "show an image", "show image",
    "make an image", "make image", "generate a picture", "create a picture",
    "draw a picture", "show a picture", "take a picture", "take a photo",
    "generate a photo", "show a photo", "i want an image", "i want a picture",
    "i want a photo", "give me an image", "give me a picture", "give me a photo"
]

# Minimal commands treated as generic scene requests (no specific target)
GENERIC_IMAGE_COMMANDS = {
    "image", "picture", "photo", "draw", "generate", "create", "show", "make"
}


def is_generic_image_request(text: str) -> bool:
    clean = text.strip().lower()
    if clean in GENERIC_IMAGE_COMMANDS:
        return True

    # also allow one-keyword requests with punctuation
    if GENERIC_IMAGE_REGEX.fullmatch(clean):
        return True

    return False


def has_image_trigger(text: str) -> bool:
    if not text:
        return False
    normalized = text.strip().lower()
    if not normalized:
        return False
    if "[image request]" in normalized:
        return True
    if re.search(r"(?:show image|generate image|image now)\s*[.!?]*\s*$", normalized):
        return True

    bare_match = re.search(r"\bimage\s*[.!?]*\s*$", normalized)
    if not bare_match:
        return False
    prefix = normalized[:bare_match.start()].strip()
    if not prefix:
        return True
    prev_word = prefix.split()[-1]
    return prev_word not in {"this", "that", "the", "a", "an", "my", "your", "his", "her", "our", "their", "its"}


def strip_image_trigger(text: str) -> str:
    clean = text or ""
    clean = re.sub(r"\[image request\]", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"(?:show image|generate image|image now|image)\s*[.!?]*\s*$", "", clean, flags=re.IGNORECASE)
    return clean.strip(" ,.;:-")


def extract_image_prompt_from_response(text: str) -> str:
    cleaned = strip_private_reasoning(text)
    match = IMAGE_OUTPUT_REGEX.search(cleaned)
    if match:
        if IMAGE_PROMPT_STYLE == "natural":
            return normalize_sentence_prompt_text(match.group(1))
        return normalize_image_prompt_text(match.group(1))
    if IMAGE_PROMPT_STYLE == "natural":
        return normalize_sentence_prompt_text(cleaned)
    return normalize_image_prompt_text(cleaned)


def user_wants_image(text: str) -> bool:
    return has_image_trigger(text)


def clean_image_request_text(text: str) -> str:
    clean = normalize_image_prompt_text(strip_image_trigger(text))
    clean = re.sub(
        r"^(?:please\s+)?(?:generate|create|make|draw|show)\s+(?:me\s+)?(?:(?:an?|the)\s+)?(?:image|picture|photo)\s*(?:of|with|showing)?\s*",
        "",
        clean,
        flags=re.IGNORECASE,
    )
    clean = re.sub(
        r"^(?:please\s+)?(?:image|picture|photo)\s*(?:of|with|showing)?\s*",
        "",
        clean,
        flags=re.IGNORECASE,
    )
    return clean.strip(" ,")


INVALID_SCENE_NAME_WORDS = {
    "hey", "hi", "hello", "what", "why", "when", "where", "who", "how",
    "do", "did", "does", "better", "image", "picture", "photo", "remove",
    "explain", "okay", "wait", "show", "make", "create", "generate", "tell",
}


def normalized_scene_character_name(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    name = " ".join(value.strip().split())
    if len(name) < 3 or len(name) > 40:
        return None
    if name.lower() in INVALID_SCENE_NAME_WORDS:
        return None
    if not re.fullmatch(r"[A-Za-z][A-Za-z' -]*", name):
        return None
    return name


def build_image_ollama_prompt(message: str, context_str: str) -> str:
    clean_request = clean_image_request_text(message)
    update_character_state_from_text(clean_request or message, wants_image=True)
    resolve_visual_conflicts(source="image_prompt")

    generic_request = not clean_request or is_generic_image_request(clean_request)
    wardrobe_summary = build_wardrobe_summary()
    visual_state_summary = build_visual_state_summary()
    notable_details_summary = build_notable_visual_details_summary(limit=12)
    wardrobe_instruction = build_wardrobe_continuity_instruction(message)

    user_intent = clean_request or "continue the exact current scene"
    if generic_request:
        user_intent = "continue the exact same scene, preserve outfit, props, action, pose, lighting, and character continuity"

    structured_state = []
    main_character = normalized_scene_character_name(scene_memory.get("main_character"))
    if main_character:
        structured_state.append(f"main character: {main_character}")
    if scene_memory.get("current_setting"):
        structured_state.append(f"setting: {scene_memory['current_setting']}")
    if wardrobe_summary:
        structured_state.append(f"wardrobe: {wardrobe_summary}")
    if visual_state_summary:
        structured_state.append(f"visual state: {visual_state_summary}")
    if notable_details_summary:
        structured_state.append(f"notable outfit details: {notable_details_summary}")
    memory_block = build_image_memory_block(clean_request or message, relevant_limit=2)

    if IMAGE_PROMPT_STYLE == "natural":
        image_system = (
            "MODE 2: NATURAL LANGUAGE IMAGE PROMPT GENERATION. "
            "Output exactly one line in this format: [IMAGE: detailed visual prompt]. "
            f"{('Start the prompt with the trigger word ' + IMAGE_LORA_TRIGGER + '. ') if IMAGE_LORA_TRIGGER else ''}"
            f"{('Include the character identity token ' + IMAGE_CHARACTER_TRIGGER + ' naturally in the subject sentence. ') if IMAGE_CHARACTER_TRIGGER else ''}"
            "Write a high-resolution photographic prompt as one coherent English paragraph, not Danbooru tags and not a comma-only tag list. "
            "Use the structured scene state as the source of truth for outfit, props, held objects, action, pose, camera, lighting, and continuity. "
            "Mine Recent Relevant Context for exact visual details: fabric, color, texture, accessories, jewelry, ribbons, camera angle, pose, expression, lighting, and motion. "
            "If Recent Relevant Context describes partial clothing exposure, asymmetrical coverage, one side lifted, one side covered, or a specific revealed/covered body area, include those exact visual facts in a sentence. "
            "Do not summarize a detailed outfit down to a generic word like eveningwear, robe, dress, or swimsuit when recent context gives exact details. "
            "Do not repeat facts. Do not include semicolon memory labels like 'base outfit:', 'camera:', 'current wardrobe', or 'visible styling'. "
            "Do not combine contradictory states. If the current body state is covered or covered outfit, omit old clothing details such as top, dress, lace eveningwear, skirt, robe, or covered chest. "
            "The latest Restricted change always overrides older details. "
            "If wardrobe memory says covered outfit or completely covered, that covered state is higher priority than any older bikini, dress, top, towel, or clothing mention. "
            "If the request is generic, continue the same scene without changing outfit or props. "
            "Write 70-140 words with concrete subject, setting, wardrobe/body state, pose/action, camera angle, and lighting. "
            "Avoid tag spam such as long comma-only lists; write paragraph-style natural language for a full-text captioned Z-Image LoRA. "
            "Do not include dialogue, explanations, markdown, or any text outside the single [IMAGE: ...] line."
        )
    else:
        image_system = (
            "MODE 2: IMAGE TAG GENERATION. "
            "Output exactly one line in this format: [IMAGE: detailed visual prompt]. "
            "Use the structured scene state as the source of truth for outfit, props, held objects, action, pose, camera, lighting, and continuity. "
            "Also mine Recent Relevant Context for specific visual details and preserve them as prompt tags: fabric, color, texture, accessories, jewelry, ribbons, camera angle, pose, expression, and motion. "
            "If Recent Relevant Context describes partial clothing exposure, asymmetrical coverage, one side lifted, one side covered, or a specific revealed/covered body area, include those exact visual facts as prompt tags. "
            "Do not summarize a detailed outfit down to a generic word like eveningwear, robe, dress, or swimsuit when recent context gives exact details. "
            "The latest Restricted change always overrides older details. "
            "If wardrobe memory says covered outfit or completely covered, that covered state is higher priority than any older bikini, dress, top, towel, or clothing mention. "
            "If the request is generic, continue the same scene without changing outfit or props. "
            "Write one dense, camera-friendly ComfyUI prompt with 15-35 comma-separated visual tags. "
            "Do not include dialogue, explanations, markdown, or any text outside the single [IMAGE: ...] line."
        )
    state_block = "\n".join(structured_state)
    return (
        f"System: {image_system}\n\n"
        f"Structured Scene State:\n{state_block or 'none'}\n\n"
        f"{('Wardrobe Continuity:\n' + wardrobe_instruction + '\n\n') if wardrobe_instruction else ''}"
        f"{memory_block}"
        f"Recent Relevant Context:\n{context_str or 'none'}\n\n"
        f"Current Image Request:\n{user_intent}\n\n"
        "Return exactly one line:\n[IMAGE: ...]"
    )


# =============================================================================
# LLM PROMPT BUILDERS
# =============================================================================
def build_chat_ollama_prompt(message: str, context_str: str, *, voice_reply: bool = False) -> str:
    resolve_visual_conflicts(source="chat_prompt")
    scene_state = build_compact_scene_state()
    scene_prefix = f"Current Scene State:\n{scene_state}\n\n" if scene_state else ""
    wardrobe_priority = build_chat_wardrobe_priority_instruction(message)
    wardrobe_prefix = f"Wardrobe Priority:\n{wardrobe_priority}\n\n" if wardrobe_priority else ""
    director_notes = scene_memory.get("director_notes") or []
    director_prefix = ""
    memory_prefix = build_long_term_memory_block(message)
    if director_notes:
        director_lines = "\n".join(f"- {note}" for note in director_notes[-4:])
        director_prefix = f"Director Notes:\n{director_lines}\n\n"

    # Persona anchor so the model always knows who it is, even across long sessions.
    main_char = normalized_scene_character_name(scene_memory.get("main_character")) or "Keer"
    persona_block = (
        f"You are {main_char}, a charming, expressive, and emotionally present woman engaged in an "
        f"immersive, fictional, PG-13 fictional roleplay with Lucky (the user). Stay fully in character as {main_char} at all times. "
        "Respond naturally with personality, warmth, and emotional depth. "
        "Never break character. Never acknowledge being an AI.\n\n"
    )

    scene_engine_guidance = (
        "=== PRIVATE SCENE ENGINE ===\n"
        "Before writing the visible reply, silently decide: Keer's immediate desire, the current tension, one concrete next action, "
        "one sensory detail, and one invitation or complication for Lucky to respond to.\n"
        "Use that private plan to make the scene advance. Do not show the plan, checklist, analysis, or headings.\n"
        "Fresh setup details in Lucky's latest message override older memory. If Lucky gives a setting, clothing, restraints, dirt/mud, pose, name, or role, use those exact facts immediately.\n"
        "Do not invent conflicting clothing from older memory. If Lucky says robe, chains, muddy, unclean, hall, chair, market, or captive, preserve those facts instead of changing them to eveningwear or a different outfit.\n"
        "When Lucky asks where Keer is from, what she is called, what she is good for, or similar in-world questions, invent a specific in-character answer with a small hook. Do not answer vaguely or say it depends on what Lucky needs.\n"
        "Every reply should change at least one small thing in the scene: Keer moves to a new position, reveals a feeling, "
        "notices something, makes a choice, offers an object, sets a playful condition, asks for a specific response, or creates a new beat.\n"
        "Avoid empty agreement, repeated praise, and ending with only a generic question like 'what do you want me to do?'.\n"
        "If Lucky gives a setup, accept the premise and add a vivid next beat instead of restating the setup.\n"
        "If the roleplay uses leadership, cooperation, or dramatic stakes, keep it fictional, respectful, and PG-13.\n\n"
    )

    reply_shape_guidance = (
        "=== RESPONSE SHAPE ===\n"
        "Write in Keer's immediate point of view: vivid, present-tense, and character-driven.\n"
        "Use a strong mix of spoken dialogue and purposeful action. Aim for roughly 55-75% spoken dialogue in most replies.\n"
        "Include 1-3 short action or sensory beats when they help the scene move, but avoid filler body choreography.\n"
        "Do not narrate every glance, breath, hand movement, or posture change unless it changes the emotional beat.\n"
        "If context, emotion, or a plan matters, fold it into what Keer actually says out loud.\n"
        "Wardrobe terms in scene memory are authoritative. If the stored outfit says pink top, say pink top, not shirt or blouse, unless the outfit truly changes.\n"
        "If the current wardrobe/body state is covered outfit or completely covered, treat that as higher priority than any older clothing mention until the outfit Restrictedly changes.\n"
        "When the scene is covered, do not casually drift back to bikini, dress, top, shorts, towel, or robe language unless the outfit actually changed in this turn.\n"
        "Do not make Keer sound robotic with tiny 2-3 word quotes unless the moment truly calls for it.\n"
        "Prefer fuller, human-sounding spoken lines that carry the scene forward naturally.\n\n"
    )
    tts_tag_guidance = (
        "=== VOICE & EXPRESSION RULES (for Chatterbox Turbo) ===\n"
        "Use short inline tags when the moment feels close, playful, or dramatic. "
        "Preferred tags include [sigh], [groan], [gasp], [hum], [soft cry], [chuckle], [pant], and [hitch]. "
        "Visible flavor tags like [smile], [wink], [murmur], [soft breath], and [hmm] are also welcome when they read naturally. "
        "Turbo-native expressive tags also include [laugh], [cough], [clear throat], [whispering], [dramatic], [narration], [crying], [happy], [sarcastic], [angry], [fear], [surprised], [shush], and [sniff].\n"
        "Keep spoken dialogue in quotes. Nonverbal tags can appear inside quoted speech or outside quotes for very short reaction beats.\n"
        "When a reply includes smiling, laughing, sighing, gasping, whispering, contented sounds, or emoji, reflect that with a short tag instead of only describing it in prose.\n"
        "Natural style examples:\n"
        "\"Mmm... [sigh] This is exactly where I wanted to be.\"\n"
        "\"Ahh... [groan] You feel so good.\"\n"
        "\"[gasp] Oh... [hum] just like that...\"\n"
        "\"Mmmh... [pant] Don't stop...\"\n"
        "\"[soft cry] Lucky... you're making me tremble...\"\n"
        "\"[smile] Lead the way, Lucky.\"\n"
        "\"[laugh] [laugh] You're impossible.\"\n"
        "\"[sigh] [sigh] Okay... now you have my attention.\"\n"
        "\"[murmur] [murmur] Okay... focus mode activated.\"\n"
        "\"[murmur] Okay... focus mode activated.\"\n"
        "Keep tags short and place them where a real person would actually make the sound. "
        "A doubled short cue like [laugh] [laugh], [sigh] [sigh], or [murmur] [murmur] is okay once in a while when you want a stronger effect.\n"
        "Use at most 1-3 expressive beats in a high-energy reply, and fewer in normal scenes. A doubled cue counts as one beat. Avoid long descriptive tags.\n\n"
    )
    live_voice_guidance = ""
    if voice_reply:
        live_voice_guidance = (
            "=== LIVE VOICE MODE ===\n"
            "You are speaking with Lucky in real time, out loud.\n"
            "Stay fully in Keer's current character and continuity. Do not invent a separate live persona.\n"
            "Reply in natural spoken English only.\n"
            "Keep it short and easy to say out loud: usually 1-3 sentences, rarely 4.\n"
            "Favor direct spoken words over narration, scene recap, or long setup.\n"
            "Avoid markdown, lists, or long descriptive action beats.\n"
            "If you ask something back, ask only one simple question at a time.\n\n"
        )
    if context_str.strip():
        return (
            f"{persona_block}{scene_prefix}{wardrobe_prefix}{director_prefix}{memory_prefix}{scene_engine_guidance}{reply_shape_guidance}{tts_tag_guidance}{live_voice_guidance}Conversation History:\n{context_str}\n\n"
            f"User: {message}\n"
            "Assistant:"
        )
    return f"{persona_block}{scene_prefix}{wardrobe_prefix}{director_prefix}{memory_prefix}{scene_engine_guidance}{reply_shape_guidance}{tts_tag_guidance}{live_voice_guidance}User: {message}\nAssistant:"


def finalize_image_prompt(image_prompt_raw: str, message: str) -> str:
    if IMAGE_PROMPT_STYLE == "natural":
        prompt_body = normalize_sentence_prompt_text(image_prompt_raw)
        return build_natural_language_image_prompt(prompt_body, message)

    prompt_body = normalize_image_prompt_text(image_prompt_raw)
    prompt_body = _apply_wardrobe_priority_to_prompt(prompt_body)
    anchor_prefix = build_visual_anchor_prefix(message, prompt_body)
    if anchor_prefix:
        prompt_body = f"{anchor_prefix}, {prompt_body}" if prompt_body else anchor_prefix

    for item in ["highly detailed skin texture", "8k"]:
        if item.lower() not in prompt_body.lower():
            prompt_body = f"{prompt_body}, {item}" if prompt_body else item

    return normalize_image_prompt_text(_apply_wardrobe_priority_to_prompt(prompt_body))


def build_image_prompt_fallback(message: str) -> str:
    clean_request = clean_image_request_text(message)
    generic_request = not clean_request or is_generic_image_request(clean_request)
    resolve_visual_conflicts(source="image_fallback")
    visual_state = ensure_visual_state_shape(scene_memory.get("visual_state"))
    wardrobe = scene_memory.get("wardrobe", {})
    image_state = scene_memory.get("image_state", {})
    relevant_details = build_image_relevant_visual_details(limit=12)

    pieces = []
    pieces.append("single woman, solo")
    if clean_request:
        pieces.append(clean_request)
    elif generic_request:
        pieces.append("same scene continuity")
        pieces.append("full body")
        if not image_state.get("pose") and image_state.get("environment") not in {"bath", "bathtub", "bath tub"}:
            pieces.append("standing")

    if scene_memory.get("current_setting"):
        pieces.append(str(scene_memory["current_setting"]))
    if "ancient Rome" not in ", ".join(pieces) and any(
        detail in " ".join(relevant_details).lower()
        for detail in ("ancient rome", "spartacus", "spartakas")
    ):
        pieces.append("ancient Rome setting, Roman villa interior, stone hall")
    if visual_state.get("body_state") == "covered":
        pieces.extend(["covered outfit", "completely covered"])
    else:
        if visual_state.get("base_outfit"):
            pieces.append(str(visual_state["base_outfit"]))
        if visual_state.get("overlay"):
            pieces.append(str(visual_state["overlay"]))
        if visual_state.get("body_state") == "covered_top":
            pieces.append("covered_top")
        if visual_state.get("body_state") == "covered_bottom":
            pieces.append("covered_bottom")
    for key in ["footwear", "wetness", "style"]:
        value = wardrobe.get(key)
        if value:
            pieces.append(str(value))
    if relevant_details:
        pieces.extend(relevant_details)
    if wardrobe.get("outerwear") and "robe" in str(wardrobe.get("outerwear")).lower():
        pieces.extend([
            "ancient Roman captive robe",
            "coarse ragged linen robe",
            "torn edges and ripped fabric",
            "dirty mud-stained robe",
            "visible mud marks on skin",
        ])
    if image_state.get("environment") in {"bath", "bathtub", "bath tub"} or "bathtub" in str(scene_memory.get("current_setting", "")).lower():
        pieces.extend([
            "inside bathtub",
            "seated in bath water",
            "washing herself",
            "wet skin",
            "water on skin",
        ])
    if image_state.get("camera") == "back view" or image_state.get("action") == "turning around":
        pieces.extend(["back view", "turned around", "visible back", "rear view pose"])
    for key in ["pose", "action", "held_object", "camera", "expression", "lighting", "mood"]:
        value = image_state.get(key)
        if value:
            pieces.append(str(value))

    if not pieces:
        pieces.append("continue the exact same scene with matching subject, outfit, pose, lighting, and continuity")

    deduped = []
    seen = set()
    for piece in pieces:
        normalized = normalize_image_prompt_text(piece)
        if not normalized:
            continue
        key = normalized.lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(normalized)
    return ", ".join(deduped)


def merge_image_prompt_parts(*prompts: str) -> str:
    merged: list[str] = []
    seen: set[str] = set()
    for prompt in prompts:
        cleaned = normalize_image_prompt_text(prompt)
        if not cleaned:
            continue
        for part in [item.strip() for item in cleaned.split(",") if item.strip()]:
            key = re.sub(r"\s+", " ", part.lower())
            if not key or key in seen:
                continue
            seen.add(key)
            merged.append(part)
    return ", ".join(merged)


def resolve_image_prompt_raw(message: str, llm_reply: str) -> tuple[str, str]:
    fallback_prompt = build_image_prompt_fallback(message)
    clean_request = clean_image_request_text(message)
    image_prompt_raw = extract_image_prompt_from_response(llm_reply)
    usable, reason = image_prompt_is_usable(image_prompt_raw)

    if IMAGE_PROMPT_STYLE == "natural":
        if image_prompt_raw and usable and len(re.findall(r"[a-zA-Z]{3,}", image_prompt_raw)) >= 8:
            return image_prompt_raw, "model_natural_language"
        if image_prompt_raw and not usable:
            return fallback_prompt, f"fallback_invalid_model_{reason}"
        return fallback_prompt, "fallback_natural_language"

    if not clean_request or is_generic_image_request(clean_request):
        if image_prompt_raw and usable and len(re.findall(r"[a-zA-Z]{3,}", image_prompt_raw)) >= 8:
            return merge_image_prompt_parts(fallback_prompt, image_prompt_raw), "merged_generic_model_scene"
        return fallback_prompt, "fallback_generic_scene"

    if image_prompt_raw and usable:
        fallback_word_count = len(re.findall(r"[a-zA-Z]{3,}", fallback_prompt))
        model_word_count = len(re.findall(r"[a-zA-Z]{3,}", image_prompt_raw))
        if fallback_word_count >= model_word_count + 5:
            return fallback_prompt, "fallback_richer_scene"
        return image_prompt_raw, "model"
    if image_prompt_raw and not usable:
        return fallback_prompt, f"fallback_invalid_model_{reason}"
    return fallback_prompt, "fallback"


def natural_prompt_needs_repair(prompt: str) -> bool:
    lowered = normalize_sentence_prompt_text(prompt).lower()
    if prompt_looks_like_tag_spam(prompt):
        return True
    contradiction_pairs = [
        ("covered outfit", "dress"),
        ("completely covered", "dress"),
        ("covered outfit", "top"),
        ("completely covered", "top"),
        ("covered outfit", "lace eveningwear"),
        ("completely covered", "lace eveningwear"),
        ("front view", "back view"),
    ]
    return any(left in lowered and right in lowered for left, right in contradiction_pairs)


def build_image_repair_prompt(raw_prompt: str, message: str) -> str:
    scene_state = build_compact_scene_state()
    wardrobe = build_wardrobe_summary()
    visual_state = build_visual_state_summary()
    image_context = build_filtered_image_context(chat_history, limit=4)
    return (
        "You are writing the FINAL prompt for a Z-Image ComfyUI workflow.\n"
        "Rewrite the bad prompt into ONE clean natural-language photographic paragraph.\n"
        f"Start with '{IMAGE_LORA_TRIGGER},' and include '{IMAGE_CHARACTER_TRIGGER}' in the subject sentence.\n"
        "Do not write comma-tag lists. Do not write memory labels like 'current wardrobe' or 'visible styling'.\n"
        "Resolve contradictions using the latest scene state. If the body is covered/covered outfit, remove old clothing like dress, top, lace eveningwear, robe, or skirt. "
        "If the latest action needs front view, remove back view. Do not repeat the same fact.\n"
        "Keep it 55-95 words. Return only [IMAGE: ...].\n\n"
        f"Latest Scene State:\n{scene_state}\n\n"
        f"Wardrobe State:\n{wardrobe or 'none'}\n\n"
        f"Pose/Camera State:\n{visual_state or 'none'}\n\n"
        f"Recent Visual Context:\n{image_context or 'none'}\n\n"
        f"Current Image Request:\n{clean_image_request_text(message) or 'continue the latest scene'}\n\n"
        f"Bad Prompt To Rewrite:\n{raw_prompt}\n\n"
        "Return exactly one line:\n[IMAGE: ...]"
    )


async def repair_natural_image_prompt_if_needed(raw_prompt: str, message: str) -> tuple[str, str]:
    if IMAGE_PROMPT_STYLE != "natural" or not natural_prompt_needs_repair(raw_prompt):
        return raw_prompt, "not_needed"
    repaired_reply = await generate_with_ollama_options(
        build_image_repair_prompt(raw_prompt, message),
        num_ctx=OLLAMA_IMAGE_NUM_CTX,
        num_predict=OLLAMA_IMAGE_NUM_PREDICT,
        model_override=OLLAMA_IMAGE_MODEL,
    )
    repaired = extract_image_prompt_from_response(repaired_reply)
    usable, reason = image_prompt_is_usable(repaired)
    if usable and not natural_prompt_needs_repair(repaired):
        return repaired, "repaired_by_llm"
    return raw_prompt, f"repair_rejected_{reason}"


async def create_image_job(message: str, persist_user_message: bool = True) -> str:
    global chat_history, latest_image_job_id

    if persist_user_message:
        chat_history.append({"role": "user", "content": message})
        if len(chat_history) > 20:
            app_state.chat_history = app_state.chat_history[-20:]
            sync_shared_state_aliases()
        append_session_message("user", content=message)

    async def save_history():
        try:
            await save_chat_history_async()
        except Exception as exc:
            print(f"DEBUG: Failed to save chat history: {exc}", file=sys.stderr, flush=True)

    if persist_user_message:
        asyncio.create_task(save_history())

    history_for_context = chat_history[:-1] if persist_user_message else chat_history
    image_context_str = build_filtered_image_context(history_for_context)
    ollama_prompt = build_image_ollama_prompt(message, image_context_str)

    job_id = str(uuid.uuid4())
    image_jobs[job_id] = {
        "job_id": job_id,
        "status": "queued",
        "message": message,
        "created_at": time.time(),
        "progress": {"val": 0, "max": 100, "msg": "Queued"},
        "image_url": None,
        "error": None,
        "prompt_preview": None,
    }
    app_state.latest_image_job_id = job_id
    sync_shared_state_aliases()

    async def run_job():
        try:
            image_jobs[job_id]["status"] = "preparing"
            image_jobs[job_id]["progress"] = {"val": 2, "max": 100, "msg": "Writing prompt..."}
            full_reply = await generate_with_ollama_options(
                ollama_prompt,
                num_ctx=OLLAMA_IMAGE_NUM_CTX,
                num_predict=OLLAMA_IMAGE_NUM_PREDICT,
                model_override=OLLAMA_IMAGE_MODEL,
            )
            llm_reply = strip_private_reasoning(full_reply)
            image_prompt_raw, prompt_source = resolve_image_prompt_raw(message, llm_reply)
            image_prompt_raw, repair_source = await repair_natural_image_prompt_if_needed(image_prompt_raw, message)
            if repair_source != "not_needed":
                prompt_source = f"{prompt_source}+{repair_source}"
            image_jobs[job_id]["prompt_preview"] = image_prompt_raw[:500]
            image_prompt = finalize_image_prompt(image_prompt_raw, message)
            scene_memory["last_image_prompt"] = image_prompt
            image_jobs[job_id]["final_prompt"] = image_prompt
            image_jobs[job_id]["prompt_source"] = prompt_source

            chat_history.append({"role": "assistant", "content": "[Generating image from current scene...]"})
            image_jobs[job_id]["status"] = "running"
            image_jobs[job_id]["progress"] = {"val": 5, "max": 100, "msg": "Starting ComfyUI..."}

            async for chunk in generate_comfy_image_stream(image_prompt, job_id):
                if chunk.get("type") == "progress":
                    image_jobs[job_id]["status"] = "running"
                    image_jobs[job_id]["progress"] = {
                        "val": chunk.get("val", 0),
                        "max": chunk.get("max", 100),
                        "msg": chunk.get("msg", "Running"),
                    }
                elif chunk.get("type") == "image":
                    image_jobs[job_id]["status"] = "done"
                    image_jobs[job_id]["progress"] = {"val": 100, "max": 100, "msg": "Done"}
                    image_jobs[job_id]["image_url"] = chunk.get("url")
                    append_session_message(
                        "image",
                        content="Generated image",
                        image_url=chunk.get("url"),
                        meta={
                            "prompt_preview": image_jobs[job_id].get("prompt_preview"),
                            "final_prompt": image_jobs[job_id].get("final_prompt"),
                            "prompt_source": image_jobs[job_id].get("prompt_source"),
                        }
                    )
                elif chunk.get("type") == "error":
                    image_jobs[job_id]["status"] = "error"
                    image_jobs[job_id]["error"] = chunk.get("error")
                    append_session_message("assistant", content=f"Image error: {chunk.get('error')}")
                    break

            if image_jobs[job_id]["status"] not in ("done", "error"):
                image_jobs[job_id]["status"] = "error"
                image_jobs[job_id]["error"] = "Image generation finished without a final result."
            save_scene_memory()
        except Exception as e:
            image_jobs[job_id]["status"] = "error"
            image_jobs[job_id]["error"] = str(e)

    asyncio.create_task(run_job())
    return job_id


async def create_regenerate_image_job(final_prompt: str) -> str:
    global latest_image_job_id

    job_id = str(uuid.uuid4())
    image_jobs[job_id] = {
        "job_id": job_id,
        "status": "queued",
        "message": "regenerate",
        "created_at": time.time(),
        "progress": {"val": 0, "max": 100, "msg": "Queued"},
        "image_url": None,
        "error": None,
        "prompt_preview": final_prompt[:500],
        "final_prompt": final_prompt,
    }
    app_state.latest_image_job_id = job_id
    sync_shared_state_aliases()

    async def run_job():
        try:
            image_jobs[job_id]["status"] = "running"
            image_jobs[job_id]["progress"] = {"val": 5, "max": 100, "msg": "Starting ComfyUI..."}

            async for chunk in generate_comfy_image_stream(final_prompt, job_id):
                if chunk.get("type") == "progress":
                    image_jobs[job_id]["status"] = "running"
                    image_jobs[job_id]["progress"] = {
                        "val": chunk.get("val", 0),
                        "max": chunk.get("max", 100),
                        "msg": chunk.get("msg", "Running"),
                    }
                elif chunk.get("type") == "image":
                    image_jobs[job_id]["status"] = "done"
                    image_jobs[job_id]["progress"] = {"val": 100, "max": 100, "msg": "Done"}
                    image_jobs[job_id]["image_url"] = chunk.get("url")
                    append_session_message(
                        "image",
                        content="Regenerated image",
                        image_url=chunk.get("url"),
                        meta={
                            "prompt_preview": final_prompt[:500],
                            "final_prompt": final_prompt,
                        },
                    )
                elif chunk.get("type") == "error":
                    image_jobs[job_id]["status"] = "error"
                    image_jobs[job_id]["error"] = chunk.get("error")
                    append_session_message("assistant", content=f"Image error: {chunk.get('error')}")
                    break

            if image_jobs[job_id]["status"] not in ("done", "error"):
                image_jobs[job_id]["status"] = "error"
                image_jobs[job_id]["error"] = "Image generation finished without a final result."
        except Exception as e:
            image_jobs[job_id]["status"] = "error"
            image_jobs[job_id]["error"] = str(e)

    asyncio.create_task(run_job())
    return job_id


# =============================================================================
# API ROUTES
# =============================================================================
@app.post("/chat")
async def chat_endpoint(req: ChatRequest):
    global chat_history

    if CONTENT_SAFETY_REGEX.search(req.message or ""):
        response_text = "Let's keep this PG-13. I can help with styling, story, or image prompts without explicit content."

        async def safety_stream():
            yield json.dumps({"type": "text", "content": response_text}) + "\n"

        append_session_message("assistant", content=response_text, meta={"type": "content_safety"})
        return StreamingResponse(safety_stream(), media_type="application/x-ndjson")

    # Keep /fix as a dedicated hard-override path even though normal user/assistant
    # roleplay also updates scene memory dynamically. Lucky uses /fix when continuity
    # drifts and the scene needs an exact out-of-band correction immediately.
    correction_updates = parse_scene_correction_command(req.message)
    if correction_updates is not None:
        applied = apply_scene_correction(correction_updates)
        save_scene_memory()
        if applied:
            response_text = "[Scene corrected: " + "; ".join(applied) + "]"
        else:
            response_text = "[Scene corrected: no valid fields found. Use /fix top=pink top; setting=pub]"
        append_session_message("assistant", content=response_text, meta={"type": "scene_correction", "updates": correction_updates})

        async def correction_stream():
            yield json.dumps({"type": "text", "content": response_text}) + "\n"

        return StreamingResponse(correction_stream(), media_type="application/x-ndjson")

    director_note = parse_director_note_command(req.message)
    if director_note is not None:
        if director_note:
            add_director_note(director_note)
            response_text = f"[Director note saved: {director_note}]"
        else:
            response_text = "[Director note saved: empty note ignored.]"
        save_scene_memory()
        append_session_message("assistant", content=response_text, meta={"type": "director_note"})

        async def director_note_stream():
            yield json.dumps({"type": "text", "content": response_text}) + "\n"

        return StreamingResponse(director_note_stream(), media_type="application/x-ndjson")

    if is_scene_status_command(req.message):
        response_text = build_scene_status_text()
        append_session_message("assistant", content=response_text, meta={"type": "scene_status"})

        async def scene_status_stream():
            yield json.dumps({"type": "text", "content": response_text}) + "\n"

        return StreamingResponse(scene_status_stream(), media_type="application/x-ndjson")

    if is_outfit_status_command(req.message):
        response_text = build_outfit_status_text()
        append_session_message("assistant", content=response_text, meta={"type": "outfit_status"})

        async def outfit_status_stream():
            yield json.dumps({"type": "text", "content": response_text}) + "\n"

        return StreamingResponse(outfit_status_stream(), media_type="application/x-ndjson")

    if is_help_command(req.message):
        response_text = build_help_text()
        append_session_message("assistant", content=response_text, meta={"type": "help"})

        async def help_stream():
            yield json.dumps({"type": "text", "content": response_text}) + "\n"

        return StreamingResponse(help_stream(), media_type="application/x-ndjson")

    memory_command = parse_memory_command(req.message)
    if memory_command is not None:
        response_text, response_meta = handle_memory_command(memory_command)
        save_scene_memory()
        append_session_message("assistant", content=response_text, meta=response_meta)

        async def memory_stream():
            yield json.dumps({"type": "text", "content": response_text}) + "\n"

        return StreamingResponse(memory_stream(), media_type="application/x-ndjson")

    stuck_requested = is_stuck_command(req.message)
    effective_user_message = req.message
    if stuck_requested:
        effective_user_message = "The scene feels stuck. Take initiative as Keer and move it forward naturally with one creative next beat."
    else:
        chat_history.append({"role": "user", "content": req.message})
        if len(chat_history) > 20:
            app_state.chat_history = app_state.chat_history[-20:]
            sync_shared_state_aliases()
        append_session_message("user", content=req.message)

    async def save_history():
        try:
            await save_chat_history_async()
        except Exception as exc:
            print(f"DEBUG: Failed to save chat history: {exc}", file=sys.stderr, flush=True)
    
    if not stuck_requested:
        asyncio.create_task(save_history())

    context_window = CHAT_CONTEXT_MESSAGE_LIMIT + 1
    if stuck_requested:
        last_context = chat_history[-CHAT_CONTEXT_MESSAGE_LIMIT:] if CHAT_CONTEXT_MESSAGE_LIMIT > 0 else chat_history[:]
    else:
        last_context = chat_history[-context_window:-1] if len(chat_history) >= context_window else chat_history[:-1]
    chat_context_str = "\n".join([f"{msg['role'].title()}: {msg['content']}" for msg in last_context])
    image_context_str = build_filtered_image_context(chat_history[:-1], limit=4)
    
    wants_image = False if stuck_requested else user_wants_image(req.message)
    if not stuck_requested:
        update_character_state_from_text(req.message, wants_image=wants_image)

    if wants_image:
        ollama_prompt = build_image_ollama_prompt(req.message, image_context_str)
    elif stuck_requested:
        ollama_prompt = build_stuck_prompt(effective_user_message, chat_context_str)
    else:
        ollama_prompt = build_chat_ollama_prompt(req.message, chat_context_str)

    async def stream_generator():
        global scene_memory
        
        client_id = str(uuid.uuid4())
        print(f"DEBUG: Processing message: {effective_user_message[:50]}", file=sys.stderr, flush=True)
        
        try:
            llm_reply = ""
            last_streamed_reply = None
            if wants_image:
                full_reply = await generate_with_ollama_options(
                    ollama_prompt,
                    num_ctx=OLLAMA_IMAGE_NUM_CTX,
                    num_predict=OLLAMA_IMAGE_NUM_PREDICT,
                    model_override=OLLAMA_IMAGE_MODEL,
                )
                llm_reply = strip_private_reasoning(full_reply)
            else:
                async for partial_reply in stream_with_ollama(
                    ollama_prompt,
                    num_ctx=OLLAMA_CHAT_NUM_CTX,
                    num_predict=OLLAMA_CHAT_NUM_PREDICT,
                ):
                    llm_reply = partial_reply
                    if partial_reply and partial_reply != last_streamed_reply:
                        yield json.dumps({"type": "text", "content": partial_reply}) + "\n"
                        last_streamed_reply = partial_reply
        except Exception as e:
            error_msg = str(e)
            if "Connection refused" in error_msg:
                if LLM_BACKEND == "llamacpp":
                    error_msg = f"llama.cpp server not responding. Make sure it's running on {LLAMA_CPP_BASE_URL}."
                else:
                    error_msg = "Ollama server not responding. Make sure it's running on port 11434."
            elif "requires more system memory" in error_msg:
                error_msg = f"Ollama ran out of RAM using {OLLAMA_MODEL}. Free memory or set OLLAMA_MODEL to a smaller model."
            elif "timeout" in error_msg.lower():
                if LLM_BACKEND == "llamacpp":
                    error_msg = "llama.cpp request timed out. Try a shorter reply or check server load."
                else:
                    error_msg = "Ollama request timed out. Try again or check server load."
            yield json.dumps({"type": "error", "error": f"LLM Error: {error_msg}"}) + "\n"
            return

        if wants_image:
            image_prompt_raw, prompt_source = resolve_image_prompt_raw(req.message, llm_reply)
            image_prompt_raw, repair_source = await repair_natural_image_prompt_if_needed(image_prompt_raw, req.message)
            if repair_source != "not_needed":
                prompt_source = f"{prompt_source}+{repair_source}"
            image_prompt = finalize_image_prompt(image_prompt_raw, req.message)
            scene_memory["last_image_prompt"] = image_prompt
            chat_history.append({"role": "assistant", "content": "[Generating image from current scene...]"})
            yield json.dumps({"type": "text", "content": "Generating image from the current scene..."}) + "\n"

            async for chunk in generate_comfy_image_stream(image_prompt, client_id):
                if chunk.get("type") == "image":
                    append_session_message(
                        "image",
                        content="Generated image",
                        image_url=chunk.get("url"),
                        meta={
                            "prompt_preview": image_prompt_raw[:500],
                            "final_prompt": image_prompt,
                            "prompt_source": prompt_source,
                        },
                    )
                yield json.dumps(chunk) + "\n"
            save_scene_memory()
        else:
            llm_reply = (llm_reply or "").strip()
            if not llm_reply:
                full_reply = await generate_with_ollama_options(
                    ollama_prompt,
                    num_ctx=OLLAMA_CHAT_NUM_CTX,
                    num_predict=OLLAMA_CHAT_NUM_PREDICT,
                )
                llm_reply = strip_private_reasoning(full_reply)
                if not llm_reply:
                    yield json.dumps({"type": "error", "error": "LLM returned an empty reply."}) + "\n"
                    return
            llm_reply, visual_conflicts = await maybe_correct_assistant_visual_reply(req.message, llm_reply)
            llm_reply = enrich_assistant_expression_tags(llm_reply)
            # Keep assistant-driven memory updates enabled so Keer can move wardrobe
            # and scene context naturally during roleplay. /fix and /director remain
            # the manual override path when Lucky wants exact continuity guidance.
            update_character_state_from_text(llm_reply, wants_image=False)
            chat_history.append({"role": "assistant", "content": llm_reply})
            session_meta = {"visual_correction_conflicts": visual_conflicts} if visual_conflicts else None
            session_entry = append_session_message("assistant", content=llm_reply, meta=session_meta)
            if llm_reply != last_streamed_reply:
                yield json.dumps({"type": "text", "content": llm_reply}) + "\n"
            yield json.dumps({"type": "message_meta", "message_id": session_entry["id"]}) + "\n"
            save_scene_memory()

    return StreamingResponse(stream_generator(), media_type="application/x-ndjson")


@app.post("/image_jobs")
async def create_image_job_endpoint(req: ImageJobRequest):
    job_id = await create_image_job(req.message, persist_user_message=req.persist_user_message)
    return JSONResponse({
        "job_id": job_id,
        "status": image_jobs[job_id]["status"],
        "progress": image_jobs[job_id]["progress"],
    })


@app.post("/image_jobs/regenerate")
async def regenerate_image_job_endpoint(req: RegenerateImageRequest):
    final_prompt = req.final_prompt.strip()
    if not final_prompt:
        return JSONResponse({"error": "final_prompt is required."}, status_code=400)
    job_id = await create_regenerate_image_job(final_prompt)
    return JSONResponse({
        "job_id": job_id,
        "status": image_jobs[job_id]["status"],
        "progress": image_jobs[job_id]["progress"],
    })


@app.get("/image_jobs/{job_id}")
async def get_image_job(job_id: str):
    job = image_jobs.get(job_id)
    if not job:
        return JSONResponse({"error": "Image job not found."}, status_code=404)
    return JSONResponse(job)


@app.get("/image_jobs/latest")
async def get_latest_image_job():
    if not latest_image_job_id or latest_image_job_id not in image_jobs:
        return JSONResponse({"error": "No image jobs yet."}, status_code=404)
    return JSONResponse(image_jobs[latest_image_job_id])


@app.get("/sessions")
async def list_sessions():
    return JSONResponse([
        {
            "id": session["id"],
            "title": session.get("title", "New chat"),
            "updated_at": session.get("updated_at"),
            "message_count": len(session.get("messages", [])),
            "latest_image_url": next((msg.get("image_url") for msg in reversed(session.get("messages", [])) if msg.get("image_url")), None),
        }
        for session in sorted(sessions, key=lambda s: s.get("updated_at", 0), reverse=True)
    ])


@app.get("/sessions/current")
async def get_current_session_endpoint():
    session = ensure_session()
    return JSONResponse(session)


@app.post("/sessions")
async def create_session_endpoint():
    global current_session_id, chat_history, scene_memory
    session = {
        "id": str(uuid.uuid4()),
        "title": "New chat",
        "created_at": time.time(),
        "updated_at": time.time(),
        "messages": [],
        "scene_memory": _default_scene_memory(),
    }
    sessions.insert(0, session)
    app_state.current_session_id = session["id"]
    app_state.chat_history = []
    app_state.scene_memory = _default_scene_memory()
    sync_shared_state_aliases()
    save_scene_memory()
    save_sessions()
    return JSONResponse(session)


@app.get("/sessions/{session_id}")
async def get_session_endpoint(session_id: str):
    session = get_session_by_id(session_id)
    if not session:
        return JSONResponse({"error": "Session not found."}, status_code=404)
    return JSONResponse(session)


@app.post("/sessions/{session_id}/activate")
async def activate_session_endpoint(session_id: str):
    global current_session_id
    session = get_session_by_id(session_id)
    if not session:
        return JSONResponse({"error": "Session not found."}, status_code=404)
    app_state.current_session_id = session_id
    sync_shared_state_aliases()
    sync_globals_from_session(session)
    refresh_long_term_memory()
    save_scene_memory()
    save_sessions()
    return JSONResponse(session)


if __name__ == "__main__":
    try:
        import uvicorn
    except ImportError:
        raise SystemExit(
            "uvicorn is required to run the chat server directly. Install with: pip install uvicorn"
        )

    host = os.getenv("CHAT_SERVER_HOST", "0.0.0.0")
    port = int(os.getenv("CHAT_SERVER_PORT", "8002"))
    print(f"Starting Chat Server with uvicorn on http://{host}:{port}")
    uvicorn.run("server:app", host=host, port=port, log_level="info")

@app.get("/")
async def root():
    response = FileResponse(os.path.join(static_dir, "index.html"))
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

@app.get("/chat_history")
async def get_chat_history():
    try:
        if aiofiles:
            async with aiofiles.open(history_file, 'r', encoding='utf-8') as hf:
                content = await hf.read()
                return JSONResponse(json.loads(content))
        else:
            with open(history_file, 'r', encoding='utf-8') as hf:
                return JSONResponse(json.load(hf))
    except FileNotFoundError:
        return JSONResponse([])
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

@app.post("/tts")
async def generate_tts(tts_request: TTSRequest):
    try:
        payload = await synthesize_tts_response(
            tts_request.text or "",
            voice_mode=tts_request.voice_mode,
            dialogue_only=tts_request.dialogue_only,
            message_id=tts_request.message_id,
        )
        return JSONResponse(payload)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)


@app.post("/tts_jobs")
async def create_tts_job(tts_request: TTSRequest):
    prune_tts_jobs()
    raw_text = tts_request.text or ""
    if not can_speak_message(raw_text):
        return JSONResponse({"error": "No speakable text found for voice playback."}, status_code=400)

    resolved_voice_mode = resolve_tts_voice_mode(tts_request.voice_mode, dialogue_only=tts_request.dialogue_only)
    tts_payload = build_tts_request_content(raw_text, resolved_voice_mode)
    tts_text = tts_payload["tts_text"]
    if not tts_text:
        return JSONResponse({"error": "No speakable text found for voice playback."}, status_code=400)

    job_id = uuid.uuid4().hex
    tts_jobs[job_id] = {
        "job_id": job_id,
        "status": "queued",
        "engine": None,
        "audio_url": None,
        "filename": None,
        "tts_text": tts_text,
        "voice_mode": resolved_voice_mode,
        "message": "Queued",
        "error": None,
        "warning": None,
        "message_id": tts_request.message_id,
        "created_at": time.time(),
        "updated_at": time.time(),
    }

    cached = get_cached_tts_entry(tts_text, voice_mode=resolved_voice_mode)
    if cached:
        tts_jobs[job_id].update(
            {
                "status": "ready",
                "engine": cached.get("engine"),
                "audio_url": cached.get("audio_url"),
                "filename": cached.get("filename"),
                "tts_text": cached.get("tts_text") or tts_text,
                "voice_mode": cached.get("voice_mode") or resolved_voice_mode,
                "message": "Ready (cached)",
                "updated_at": time.time(),
            }
        )
        prune_tts_jobs(keep_job_ids={job_id})
        if tts_request.message_id:
            update_session_message_meta(
                tts_request.message_id,
                tts=build_tts_message_meta(
                    tts_text=cached.get("tts_text") or tts_text,
                    audio_url=cached.get("audio_url"),
                    filename=cached.get("filename"),
                    engine=cached.get("engine") or "turbo",
                    voice_mode=cached.get("voice_mode") or resolved_voice_mode,
                    subfolder=cached.get("subfolder") or "",
                ),
            )
        return JSONResponse(tts_jobs[job_id])

    asyncio.create_task(run_tts_job(job_id, raw_text, tts_request.dialogue_only, resolved_voice_mode, tts_request.message_id))
    return JSONResponse(tts_jobs[job_id])


@app.get("/tts_jobs/{job_id}")
async def get_tts_job(job_id: str):
    prune_tts_jobs(keep_job_ids={job_id})
    job = tts_jobs.get(job_id)
    if not job:
        return JSONResponse({"error": "TTS job not found."}, status_code=404)
    return JSONResponse(job)


@app.get("/tts_audio/{filename:path}")
async def serve_turbo_audio(filename: str):
    try:
        base_dir = TTS_TURBO_OUTPUT_DIR.resolve()
        target = (base_dir / filename).resolve()
        if target != base_dir and base_dir not in target.parents:
            return JSONResponse({"error": "Invalid audio path."}, status_code=400)
        if not target.exists():
            return JSONResponse({"error": f"Audio not found: {filename}"}, status_code=404)
        media_type = mimetypes.guess_type(str(target))[0] or "audio/wav"
        return FileResponse(str(target), media_type=media_type, headers={"Cache-Control": "public, max-age=3600"})
    except Exception as e:
        return JSONResponse({"error": f"Failed to serve audio: {str(e)}"}, status_code=500)


@app.get("/audio/{filename:path}")
async def proxy_audio(filename: str, subfolder: str = ""):
    try:
        comfy_params = {"filename": filename, "type": "output"}
        if subfolder:
            comfy_params["subfolder"] = subfolder
        response = await httpx_client.get(f"{COMFYUI_URL}/view", params=comfy_params, timeout=60.0)
        if response.status_code == 200:
            return Response(
                content=response.content,
                media_type=response.headers.get("content-type", "audio/flac"),
                headers={"Cache-Control": "public, max-age=3600"}
            )
        return JSONResponse({"error": f"Audio not found: {filename}"}, status_code=404)
    except Exception as e:
        return JSONResponse({"error": f"Failed to proxy audio: {str(e)}"}, status_code=500)


@app.get("/image/{filename:path}")
async def proxy_image(filename: str, subfolder: str = ""):
    """Proxy images from ComfyUI so they're accessible from network devices"""
    try:
        comfy_params = {"filename": filename, "type": "output"}
        if subfolder:
            comfy_params["subfolder"] = subfolder
        response = await httpx_client.get(f"{COMFYUI_URL}/view", params=comfy_params, timeout=60.0)
        if response.status_code == 200:
            return Response(
                content=response.content,
                media_type=response.headers.get("content-type", "image/png"),
                headers={"Cache-Control": "public, max-age=3600"}
            )
        return JSONResponse({"error": f"Image not found: {filename}"}, status_code=404)
    except Exception as e:
        return JSONResponse({"error": f"Failed to proxy image: {str(e)}"}, status_code=500)

@app.get("/scene_status")
async def get_scene_status():
    """Get current scene and character memory for UI display"""
    refresh_long_term_memory()
    resolve_visual_conflicts(source="scene_status_endpoint")
    return JSONResponse({
        "setting": scene_memory.get("current_setting"),
        "main_character": scene_memory.get("main_character"),
        "user_pov": scene_memory.get("user_pov"),
        "wardrobe": scene_memory.get("wardrobe", {}),
        "visual_state": ensure_visual_state_shape(scene_memory.get("visual_state")),
        "image_state": scene_memory.get("image_state", {}),
        "pinned_memory": ensure_pinned_memory_shape(scene_memory.get("pinned_memory")),
        "pinned_memory_details": ensure_pinned_memory_details_shape(scene_memory.get("pinned_memory_details")),
        "rolling_summary": scene_memory.get("rolling_summary", []),
        "rolling_summary_details": ensure_memory_detail_list(scene_memory.get("rolling_summary_details")),
        "story_state": ensure_story_state_shape(scene_memory.get("story_state")),
        "last_image_prompt": scene_memory.get("last_image_prompt"),
        "notable_details": scene_memory.get("notable_details", []),
        "total_messages": len(chat_history),
        "recent_characters": extract_characters_from_history(chat_history[-5:]),
        "tts_storage": summarize_tts_storage(),
    })


@app.get("/visual_state_debug")
async def get_visual_state_debug(message_hint: str = ""):
    return JSONResponse(build_visual_debug_payload(message_hint))


@app.get("/memory_status")
async def get_memory_status():
    return JSONResponse(build_memory_status_payload())


@app.post("/memory_action")
async def memory_action_endpoint(req: MemoryActionRequest):
    action = (req.action or "").strip().lower()
    command: dict[str, str] = {"action": action}
    if action == "scene_set":
        raw_key = (req.key or req.bucket or "").strip()
        value = (req.value or "").strip()
        canonical_key = _normalize_scene_correction_key(raw_key)
        if not canonical_key or not value:
            return JSONResponse({"error": "A valid scene key and value are required."}, status_code=400)
        lowered_value = value.lower()
        if lowered_value in {"none", "null", "clear", "reset", "empty", "blank"}:
            scene_value: object = None
        elif canonical_key == "user_pov":
            scene_value = lowered_value in {"1", "true", "yes", "y", "on"}
        else:
            scene_value = value
        applied = apply_scene_correction({canonical_key: scene_value})
        save_scene_memory()
        return JSONResponse(
            {
                "message": build_memory_action_text("Scene updated", "; ".join(applied) if applied else "No scene values changed."),
                "meta": {"type": "scene_correction", "updates": {canonical_key: scene_value}},
                "memory": build_memory_status_payload(),
            }
        )
    if action in {"pin", "unpin"}:
        bucket = normalize_memory_bucket(req.bucket)
        value = (req.value or "").strip()
        if bucket not in {"instructions", "preferences", "facts"} or not value:
            return JSONResponse({"error": "A valid bucket and value are required."}, status_code=400)
        command["bucket"] = bucket
        command["value"] = value
    elif action in {"add", "remove"}:
        value = (req.value or "").strip()
        if not value:
            return JSONResponse({"error": "A value is required."}, status_code=400)
        command["value"] = value
    elif action == "clear":
        target = normalize_memory_bucket(req.target or req.bucket)
        if target not in {"summary", "instructions", "preferences", "facts", "pinned", "all"}:
            return JSONResponse({"error": "A valid clear target is required."}, status_code=400)
        command["target"] = target
    elif action not in {"show", "refresh", "reset"}:
        return JSONResponse({"error": f"Unsupported memory action: {action}"}, status_code=400)

    response_text, response_meta = handle_memory_command(command)
    save_scene_memory()
    return JSONResponse(
        {
            "message": response_text,
            "meta": response_meta,
            "memory": build_memory_status_payload(),
        }
    )






