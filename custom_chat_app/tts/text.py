"""
Pure TTS text-processing helpers for the chat app.

These functions normalize assistant text before TTS synthesis, derive speech
segments, and build cache keys. They have no runtime state dependencies.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from custom_chat_app.config import (
    EMOJI_TTS_TAGS,
    SUPPORTED_TTS_TAGS,
    TTS_TAG_ALIASES,
    TTS_TURBO_REFERENCE_AUDIO,
    TTS_TURBO_SEGMENT_GAP_MS,
)
from custom_chat_app.regex_patterns import (
    BRACKET_TTS_TAG_REGEX,
    IMAGE_STATUS_LINE_REGEX,
    INLINE_QUOTE_REGEX,
    INLINE_TTS_TOKEN_REGEX,
    NARRATION_LEAD_REGEX,
    THOUGHT_TAG_REGEX,
)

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


def can_speak_message(text: str) -> bool:
    trimmed = (text or "").strip()
    if not trimmed:
        return False
    if IMAGE_STATUS_LINE_REGEX.match(trimmed):
        return False
    return not re.match(r"^\[(current outfit|scene corrected|current scene|story goal updated|story focus updated)\b", trimmed, re.IGNORECASE)


def strip_private_reasoning(text: str) -> str:
    cleaned = THOUGHT_TAG_REGEX.sub("", text or "").strip()
    if not cleaned:
        return ""

    channel_tag_regex = re.compile(r"<\|?channel\|?>", re.IGNORECASE)
    channel_label_regex = re.compile(r"^(thought|analysis|final|assistant)\b[:\s-]*", re.IGNORECASE)
    channel_matches = list(channel_tag_regex.finditer(cleaned))
    if not channel_matches:
        return cleaned

    first_tail = cleaned[channel_matches[0].end():].lstrip()
    first_label_match = channel_label_regex.match(first_tail)
    first_label = first_label_match.group(1).lower() if first_label_match else ""

    if first_label in {"thought", "analysis"} or (channel_matches[0].start() == 0 and len(channel_matches) == 1 and not first_label):
        if len(channel_matches) == 1:
            return ""
        visible = cleaned[channel_matches[-1].end():].lstrip()
        return channel_label_regex.sub("", visible, count=1).strip()

    visible = cleaned[channel_matches[-1].end():].lstrip()
    return channel_label_regex.sub("", visible, count=1).strip()


def normalize_inline_tts_tags(text: str) -> str:
    def replace_tag(match: re.Match[str]) -> str:
        raw_tag = match.group(0)
        canonical_tag = canonicalize_tts_tag_text(raw_tag)
        if canonical_tag:
            return canonical_tag

        inner = re.sub(r"\s+", " ", match.group(1).strip())
        return f"[{inner}]" if inner else raw_tag

    return BRACKET_TTS_TAG_REGEX.sub(replace_tag, text or "")


def normalize_emoji_tts_tags(text: str) -> str:
    if not text:
        return ""

    normalized = text
    for emoji, tag in EMOJI_TTS_TAGS.items():
        normalized = normalized.replace(emoji, f" {tag} ")
    return re.sub(r"[ \t]+", " ", normalized).strip()


def normalize_tts_source_text(text: str) -> str:
    cleaned = strip_private_reasoning(text)
    cleaned = normalize_inline_tts_tags(cleaned)
    cleaned = normalize_emoji_tts_tags(cleaned)
    return cleaned.replace("\r\n", "\n").strip()


def infer_visible_expression_tag(text: str) -> str | None:
    candidate = (text or "").strip()
    if not candidate:
        return None

    for pattern, tag in VISIBLE_TTS_TAG_KEYWORDS:
        if pattern.search(candidate):
            return tag

    return None


def is_emoji_only_line(text: str) -> bool:
    candidate = (text or "").strip()
    if not candidate:
        return False

    stripped = candidate
    for emoji in EMOJI_TTS_TAGS:
        stripped = stripped.replace(emoji, "")
    stripped = re.sub(r"[\s!?.~,;:'\"`*_()-]+", "", stripped)
    return not stripped


def infer_emoji_expression_tag(text: str) -> str | None:
    candidate = (text or "").strip()
    for char in candidate:
        tag = EMOJI_TTS_TAGS.get(char)
        if tag:
            return tag
    return None


def inject_tag_into_first_quote(line: str, tag: str) -> str:
    def replace_quote(match: re.Match[str]) -> str:
        content = match.group(1).strip()
        if not content or content.startswith("["):
            return match.group(0)
        return f'"{tag} {content}"'

    return INLINE_QUOTE_REGEX.sub(replace_quote, line, count=1)


def extract_inline_action_text(line: str) -> str:
    match = re.search(r"\*([^*\n]+)\*", line or "")
    return match.group(1).strip() if match else ""


def expand_visible_expression_tag(tag: str, remaining_budget: int) -> str:
    normalized = (tag or "").strip()
    if remaining_budget >= 2 and re.fullmatch(r"\[[^\]\n]+\]", normalized):
        return f"{normalized} {normalized}"
    return normalized


def count_visible_expression_tags(tag_text: str) -> int:
    return len(BRACKET_TTS_TAG_REGEX.findall(tag_text or ""))


def enrich_assistant_expression_tags(text: str, max_total_tags: int = 6) -> str:
    source = (text or "").replace("\r\n", "\n").strip()
    if not source:
        return source

    lines = source.splitlines()
    current_tag_total = len(BRACKET_TTS_TAG_REGEX.findall(source))
    remaining_budget = max(0, max_total_tags - current_tag_total)
    if remaining_budget <= 0:
        return source

    for index, raw_line in enumerate(lines):
        if remaining_budget <= 0:
            break

        line = raw_line.strip()
        if not line:
            continue
        if BRACKET_TTS_TAG_REGEX.search(line):
            continue

        emoji_tag = infer_emoji_expression_tag(line)
        if emoji_tag and is_emoji_only_line(line):
            rendered_tag = expand_visible_expression_tag(emoji_tag, remaining_budget)
            rendered_tag_cost = count_visible_expression_tags(rendered_tag)
            lines[index] = rendered_tag
            remaining_budget -= rendered_tag_cost
            continue

        action_text = extract_inline_action_text(line)
        if action_text:
            inferred_tag = infer_visible_expression_tag(action_text)
            if inferred_tag:
                rendered_tag = expand_visible_expression_tag(inferred_tag, remaining_budget)
                rendered_tag_cost = count_visible_expression_tags(rendered_tag)
                next_index = index + 1
                while next_index < len(lines) and not lines[next_index].strip():
                    next_index += 1

                if next_index < len(lines):
                    next_line = lines[next_index].strip()
                    if INLINE_QUOTE_REGEX.search(next_line) and not BRACKET_TTS_TAG_REGEX.search(next_line):
                        lines[next_index] = inject_tag_into_first_quote(lines[next_index], rendered_tag)
                        remaining_budget -= rendered_tag_cost
                        continue

                if not BRACKET_TTS_TAG_REGEX.search(line):
                    lines[index] = f"{raw_line} {rendered_tag}"
                    remaining_budget -= rendered_tag_cost
                    continue

        if line.startswith("*") and line.endswith("*"):
            inferred_tag = infer_visible_expression_tag(line)
            if not inferred_tag:
                continue

            rendered_tag = expand_visible_expression_tag(inferred_tag, remaining_budget)
            rendered_tag_cost = count_visible_expression_tags(rendered_tag)
            next_index = index + 1
            while next_index < len(lines) and not lines[next_index].strip():
                next_index += 1

            if next_index < len(lines):
                next_line = lines[next_index].strip()
                if INLINE_QUOTE_REGEX.search(next_line) and not BRACKET_TTS_TAG_REGEX.search(next_line):
                    lines[next_index] = inject_tag_into_first_quote(lines[next_index], rendered_tag)
                    remaining_budget -= rendered_tag_cost
                    continue

            lines[index] = f"{raw_line} {rendered_tag}"
            remaining_budget -= rendered_tag_cost
            continue

        if INLINE_QUOTE_REGEX.search(line):
            inferred_tag = infer_visible_expression_tag(line)
            if inferred_tag:
                rendered_tag = expand_visible_expression_tag(inferred_tag, remaining_budget)
                rendered_tag_cost = count_visible_expression_tags(rendered_tag)
                lines[index] = inject_tag_into_first_quote(raw_line, rendered_tag)
                remaining_budget -= rendered_tag_cost

    return "\n".join(lines).strip()


def normalize_tts_segment_text(text: str) -> str:
    candidate = re.sub(r"\s+", " ", (text or "").strip())
    canonical_tag = canonicalize_tts_tag_text(candidate)
    if canonical_tag:
        return canonical_tag
    if re.fullmatch(r"\[[^\]]+\]", candidate) and len(candidate) > 2:
        candidate = candidate[1:-1].strip()
    candidate = candidate.strip(" \t*")
    candidate = candidate.strip(" \t-,:;")
    candidate = candidate.replace("\u201c", '"').replace("\u201d", '"')
    candidate = re.sub(r"\s+", " ", candidate).strip()
    return candidate


def canonicalize_tts_tag_text(text: str) -> str | None:
    candidate = re.sub(r"\s+", " ", (text or "").strip())
    if not (candidate.startswith("[") and candidate.endswith("]") and len(candidate) > 2):
        return None

    inner = re.sub(r"\s+", " ", candidate[1:-1].strip().lower())
    inner = TTS_TAG_ALIASES.get(inner, inner)
    if inner in SUPPORTED_TTS_TAGS:
        return f"[{inner}]"
    return None


def looks_like_narration_line(text: str) -> bool:
    trimmed = normalize_tts_segment_text(text)
    if not trimmed:
        return False
    if canonicalize_tts_tag_text(trimmed):
        return True
    if re.match(r"^\*[^*]+\*$", trimmed) or re.match(r"^\([^)]*\)$", trimmed):
        return True
    return bool(NARRATION_LEAD_REGEX.match(trimmed))


def _append_tts_segment(segments: list[dict[str, str]], role: str, text: str) -> None:
    candidate = normalize_tts_segment_text(text)
    if not candidate:
        return
    if segments and segments[-1]["role"] == role:
        segments[-1]["text"] = f"{segments[-1]['text']} {candidate}".strip()
        return
    segments.append({"role": role, "text": candidate})


def _append_classified_tts_text(segments: list[dict[str, str]], text: str, *, prefer_narration: bool = False) -> None:
    candidate = normalize_tts_segment_text(text)
    if not candidate:
        return
    role = "narration" if prefer_narration or looks_like_narration_line(candidate) else "dialogue"
    _append_tts_segment(segments, role, candidate)


def truncate_tts_segments(segments: list[dict[str, str]], max_chars: int = 1200) -> list[dict[str, str]]:
    truncated: list[dict[str, str]] = []
    remaining = max_chars

    for segment in segments:
        text = normalize_tts_segment_text(segment.get("text", ""))
        if not text or remaining <= 0:
            break

        separator_len = 1 if truncated else 0
        allowance = remaining - separator_len
        if allowance <= 0:
            break

        if len(text) > allowance:
            clipped = text[:allowance].rsplit(" ", 1)[0].strip()
            if not clipped:
                clipped = text[:allowance].strip()
            if clipped:
                _append_tts_segment(truncated, segment.get("role", "dialogue"), clipped)
            break

        _append_tts_segment(truncated, segment.get("role", "dialogue"), text)
        remaining -= len(text) + separator_len

    return truncated


def extract_mixed_tts_segments(text: str) -> list[dict[str, str]]:
    cleaned = normalize_tts_source_text(text)
    if not cleaned:
        return []

    segments: list[dict[str, str]] = []
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        matches = list(INLINE_TTS_TOKEN_REGEX.finditer(line))
        cursor = 0
        for match in matches:
            start, end = match.span()
            if start > cursor:
                _append_classified_tts_text(segments, line[cursor:start], prefer_narration=bool(matches))

            if match.group(1) is not None:
                _append_tts_segment(segments, "dialogue", match.group(1))
            elif match.group(2) is not None:
                _append_tts_segment(segments, "narration", match.group(2).strip("* "))
            elif match.group(3) is not None:
                _append_tts_segment(segments, "narration", match.group(3).strip("() "))
            elif match.group(4) is not None:
                canonical_tag = canonicalize_tts_tag_text(match.group(4))
                if canonical_tag:
                    _append_tts_segment(segments, "narration", canonical_tag)
                else:
                    _append_tts_segment(segments, "narration", match.group(4).strip("[] "))

            cursor = end

        if cursor < len(line):
            _append_classified_tts_text(segments, line[cursor:], prefer_narration=bool(matches))

    return truncate_tts_segments(segments)


def extract_tts_text(text: str, dialogue_only: bool = True) -> str:
    cleaned = normalize_tts_source_text(text)
    if not cleaned:
        return ""

    quoted_lines = [segment.strip() for segment in re.findall(r'"([^"\n][^"]*)"', cleaned) if segment.strip()]
    if dialogue_only and quoted_lines:
        candidate = " ".join(quoted_lines)
    else:
        candidate_lines = []
        for raw_line in cleaned.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if dialogue_only and line.startswith("*") and line.endswith("*"):
                continue
            line = re.sub(r"\*([^*]+)\*", r"\1", line)
            line = line.strip("* ").strip()
            if line:
                candidate_lines.append(line)
        candidate = " ".join(candidate_lines)
        if dialogue_only and not candidate and quoted_lines:
            candidate = " ".join(quoted_lines)

    candidate = candidate.replace("\u201c", '"').replace("\u201d", '"')
    candidate = re.sub(r"\s+", " ", candidate).strip()
    return candidate[:1200]


def resolve_tts_voice_mode(voice_mode: str | None = None, dialogue_only: bool = True) -> str:
    candidate = (voice_mode or "").strip().lower()
    if candidate in {"dialogue", "mixed"}:
        return candidate
    return "dialogue" if dialogue_only else "mixed"


def build_tts_request_content(text: str, voice_mode: str = "dialogue") -> dict:
    resolved_voice_mode = resolve_tts_voice_mode(voice_mode, dialogue_only=(voice_mode == "dialogue"))
    if resolved_voice_mode == "dialogue":
        tts_text = extract_tts_text(text, dialogue_only=True)
        segments = [{"role": "dialogue", "text": tts_text}] if tts_text else []
        return {"voice_mode": resolved_voice_mode, "tts_text": tts_text, "segments": segments}

    segments = extract_mixed_tts_segments(text)
    if not segments:
        fallback_text = extract_tts_text(text, dialogue_only=False)
        segments = [{"role": "narration", "text": fallback_text}] if fallback_text else []

    tts_text = " ".join(segment["text"] for segment in segments).strip()
    return {"voice_mode": resolved_voice_mode, "tts_text": tts_text[:1200], "segments": segments}


def estimate_tts_max_new_tokens(text: str) -> int:
    words = len(re.findall(r"\b[\w']+\b", text))
    return max(200, min(1200, 120 + (words * 10)))


def build_tts_cache_key(tts_text: str, voice_mode: str = "dialogue") -> str:
    resolved_voice_mode = resolve_tts_voice_mode(voice_mode, dialogue_only=(voice_mode == "dialogue"))
    normalized = re.sub(r"\s+", " ", (tts_text or "").strip())
    shared_reference_audio = Path(TTS_TURBO_REFERENCE_AUDIO).name.lower()
    payload = {
        "v": 4,
        "tts_text": normalized,
        "voice_mode": resolved_voice_mode,
        "reference_audio": shared_reference_audio,
        "narration_reference_audio": shared_reference_audio if resolved_voice_mode == "mixed" else "",
        "segment_gap_ms": TTS_TURBO_SEGMENT_GAP_MS if resolved_voice_mode == "mixed" else 0,
    }
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(serialized.encode("utf-8")).hexdigest()

