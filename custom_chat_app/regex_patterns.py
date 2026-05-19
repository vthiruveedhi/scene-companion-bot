"""
regex_patterns.py â€” All pre-compiled regex patterns for the chat app.

Import from here instead of re-compiling in server.py or other modules:
    from custom_chat_app.regex_patterns import CONTENT_SAFETY_REGEX, TOP_CLOTHING_REGEX, ...
"""
import re

# ---------------------------------------------------------------------------
# content safety / content gating
# ---------------------------------------------------------------------------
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

# ---------------------------------------------------------------------------
# LLM output cleaning
# ---------------------------------------------------------------------------
THOUGHT_TAG_REGEX = re.compile(
    r"<(?:think|thought)>.*?</(?:think|thought)>",
    re.DOTALL | re.IGNORECASE,
)
CHANNEL_TAG_REGEX = re.compile(r"<\|?channel\|?>", re.IGNORECASE)
CHANNEL_LABEL_REGEX = re.compile(
    r"^(thought|analysis|final|assistant)\b[:\s-]*",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Image requests
# ---------------------------------------------------------------------------
GENERIC_IMAGE_REGEX = re.compile(
    r"(?:image|picture|photo|draw|generate|create|show|make)[.!?]?",
    re.IGNORECASE,
)
IMAGE_TRIGGER_REGEX = re.compile(
    r"(?:\[image request\]|(?:show image|generate image|image now|image)\s*[.!?]*\s*$)",
    re.IGNORECASE,
)
IMAGE_OUTPUT_REGEX = re.compile(r"\[IMAGE:\s*(.*?)\]", re.IGNORECASE | re.DOTALL)
IMAGE_STATUS_LINE_REGEX = re.compile(
    r"^\[(Generating image|Image generated|Image error)",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Clothing / wardrobe
# ---------------------------------------------------------------------------
TOP_CLOTHING_REGEX = re.compile(
    r"\b(?:(?P<color>white|black|blue|red|pink|green|yellow|orange|purple|brown|beige|tan|gray|grey|cream)\s+)?"
    r"(?:\w+\s+){0,2}?"
    r"(?P<item>fishnet top|net top|mesh top|mesh thing|bikini top|halter top|crop top|tank top|"
    r"t-shirt|tee shirt|button-down shirt|button up shirt|shirt|blouse|sports top|fitted top|"
    r"hoodie|sweater|jacket|top|camisole|corset|tube top)\b",
    re.IGNORECASE,
)
BOTTOM_CLOTHING_REGEX = re.compile(
    r"\b(?:(?P<color>white|black|blue|red|pink|green|yellow|orange|purple|brown|beige|tan|gray|grey|cream)\s+)?"
    r"(?:\w+\s+){0,2}?"
    r"(?P<item>bikini bottom|jeans|shorts|skirt|pants|leggings|trousers|shorts|shorts|briefs|"
    r"boyshorts|boy shorts|shorts|shorts|bottom)\b",
    re.IGNORECASE,
)
FULL_OUTFIT_REGEX = re.compile(
    r"\b(?P<item>slip dress|nightgown|gown|romper|jumpsuit|catsuit|onesie|bikini|swimsuit|"
    r"dress|eveningwear|bodysuit|teddy)\b",
    re.IGNORECASE,
)
SLIP_OUTFIT_REGEX = re.compile(
    r"\b(?:a|an|the|my|your|his|her|this|that|silk|silky|satin|lace|lacy|lightweight|"
    r"white|black|blue|red|pink|green|yellow|orange|purple|brown|beige|tan|gray|grey|cream)"
    r"(?:\s+\w+){0,2}\s+(?P<item>slip)\b",
    re.IGNORECASE,
)
FOOTWEAR_REGEX = re.compile(
    r"\b(?:(?P<color>white|black|blue|red|pink|green|yellow|orange|purple|brown|beige|tan|gray|grey|cream)\s+)?"
    r"(?:\w+\s+){0,2}?"
    r"(?P<item>high heels|heels|stilettos|sneakers|boots|sandals|loafers|flats|pumps)\b",
    re.IGNORECASE,
)
WARDROBE_CHANGE_REGEX = re.compile(
    r"\b(change|switch|swap|replace|put on|wear|wearing|dress(?:ed)? in|outfit|clothes|clothing|"
    r"shirt|top|blouse|jacket|hoodie|sweater|jeans|pants|shorts|skirt|dress|eveningwear|bikini|swimsuit)\b",
    re.IGNORECASE,
)

# Clothing-context prefix regexes (used to decide worn/held/removed)
HELD_PREFIX_REGEX = re.compile(
    r"(holding|carry(?:ing)?|pick(?:ed|ing)? up|grab(?:bed|bing)?|clutch(?:ed|ing)?|"
    r"show(?:ing)? off|hold(?:ing)? up)\s+(?:the\s+)?$",
    re.IGNORECASE,
)
REMOVAL_PREFIX_REGEX = re.compile(
    r"(remove(?:d|ing)?|take(?:n|ing)? off|took off|pull(?:ed|ing)? off|peeled?(?: off|ing off)?|"
    r"shrug(?:ged|ging)? off|strip(?:ped|ping)? off|slip(?:ped|ping)? out of|"
    r"toss(?:ed|ing)?(?: aside)?|throw(?:ing|n)?(?: away| aside)?|drop(?:ped|ping)?|"
    r"discard(?:ed|ing)?|shed|shedding|kick(?:ed|ing)? off|let(?:ting)? .* fall(?:ing)?|"
    r"ease(?:d|ing)? .* down|slide(?:d|ing)? .* down|lower(?:ed|ing)? .* down)\s+(?:the\s+)?$",
    re.IGNORECASE,
)
ABSENCE_PREFIX_REGEX = re.compile(
    r"(no|without|not wearing|wearing no|wearing nothing but|minus|out of)"
    r"\s+(?:the\s+|a\s+|an\s+|my\s+|your\s+|his\s+|her\s+|any\s+)?$",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Scene / memory commands
# ---------------------------------------------------------------------------
SCENE_FIX_REGEX = re.compile(r"^\s*/fix\s+(?P<body>.+?)\s*$", re.IGNORECASE | re.DOTALL)
SCENE_BLOCK_REGEX = re.compile(r"^\s*\[\[\s*scene\s*:\s*(?P<body>.+?)\s*\]\]\s*$", re.IGNORECASE | re.DOTALL)
DIRECTOR_NOTE_REGEX = re.compile(r"^\s*/(?:director|note|god)\s+(?P<body>.+?)\s*$", re.IGNORECASE | re.DOTALL)
SCENE_STATUS_REGEX = re.compile(r"^\s*/(?:scene|state)\s*$", re.IGNORECASE)
OUTFIT_STATUS_REGEX = re.compile(r"^\s*/(?:outfit|wardrobe)\s*$", re.IGNORECASE)
HELP_COMMAND_REGEX = re.compile(r"^\s*/help\s*$", re.IGNORECASE)
STUCK_COMMAND_REGEX = re.compile(r"^\s*/stuck\s*$", re.IGNORECASE)
MEMORY_COMMAND_REGEX = re.compile(r"^\s*/memory(?:\s+(?P<body>.+?))?\s*$", re.IGNORECASE | re.DOTALL)

# ---------------------------------------------------------------------------
# Pose / scene hints
# ---------------------------------------------------------------------------
POSE_HINT_REGEX = re.compile(
    r"\b(full body|standing|sitting|kneeling|lying|leaning|walking|"
    r"close-up|portrait|selfie|from behind|back view|side view|front view|over the shoulder)\b",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# TTS tag patterns
# ---------------------------------------------------------------------------
BRACKET_TTS_TAG_REGEX = re.compile(r"\[([^\]\n]+)\]")
INLINE_TTS_TOKEN_REGEX = re.compile(r'"([^"\n][^"]*)"|\*([^*\n]+)\*|\(([^()\n]+)\)|\[([^\]\n]+)\]')
INLINE_QUOTE_REGEX = re.compile(r'"([^"\n][^"]*)"')
NARRATION_LEAD_REGEX = re.compile(
    r"^(?:i|she|he|they|we|you|my|the|a|an)\s+"
    r"(?:smile(?:s|d)?|laugh(?:s|ed)?|look(?:s|ed)?|lean(?:s|ed)?|move(?:s|d)?|step(?:s|ped)?|turn(?:s|ed)?|"
    r"nod(?:s|ded)?|whisper(?:s|ed)?|hum(?:s|med)?|breathe(?:s|d)?|grin(?:s|ned)?|blush(?:es|ed)?|sigh(?:s|ed)?|"
    r"pause(?:s|d)?|walk(?:s|ed)?|stand(?:s|ing|stood)?|sit(?:s|ting|sat)?|kneel(?:s|ed|ing)?|"
    r"lie(?:s|d|lay|lying)?|run(?:s|ning|ran)?|glance(?:s|d)?|tilt(?:s|ed)?|bite(?:s|bit|biting)?|"
    r"touch(?:es|ed)?|reach(?:es|ed)?|pull(?:s|ed)?|push(?:es|ed)?|let(?:s)?|arch(?:es|ed)?|freeze(?:s|d)?|"
    r"open(?:s|ed)?|close(?:s|d)?|lift(?:s|ed)?|drop(?:s|ped)?|place(?:s|d)?|guide(?:s|d)?|hold(?:s|ing|held)?)\b",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Character extraction helpers
# ---------------------------------------------------------------------------
EXTRACT_CHARS_QUOTED_RE = re.compile(r"['\"]([A-Z][a-z]+)['\"]")
EXTRACT_CHARS_SENT_RE = re.compile(r"[.!?]")

# ---------------------------------------------------------------------------
# Memory token regex (used for overlap scoring)
# ---------------------------------------------------------------------------
MEMORY_TOKEN_REGEX = re.compile(r"[a-z0-9']+")

