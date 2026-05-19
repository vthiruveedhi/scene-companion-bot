"""
state.py - shared mutable app state and a few schema helpers.

This module is intentionally boring: module-level containers for mutable
runtime state, plus small helper functions that describe the session/scene
shape used across the app.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from pathlib import Path


def _default_scene_memory() -> dict:
    return {
        "current_setting": None,
        "main_character": None,
        "user_pov": True,
        "notable_details": [],
        "director_notes": [],
        "rolling_summary": [],
        "summary_message_count": 0,
        "pinned_memory": {
            "instructions": [],
            "preferences": [],
            "facts": [],
        },
        "pinned_memory_details": {
            "instructions": [],
            "preferences": [],
            "facts": [],
        },
        "manual_pinned_memory": {
            "instructions": [],
            "preferences": [],
            "facts": [],
        },
        "manual_pinned_memory_details": {
            "instructions": [],
            "preferences": [],
            "facts": [],
        },
        "removed_pinned_memory": {
            "instructions": [],
            "preferences": [],
            "facts": [],
        },
        "manual_rolling_summary": [],
        "rolling_summary_details": [],
        "manual_rolling_summary_details": [],
        "removed_rolling_summary": [],
        "story_state": {
            "relationship_tone": None,
            "active_goal": None,
            "current_focus": None,
            "open_loops": [],
            "recent_promises": [],
        },
        "memory_override_revision": 0,
        "last_image_prompt": None,
        "wardrobe": {
            "top": None,
            "bottom": None,
            "outerwear": None,
            "footwear": None,
            "full_outfit": None,
            "covered_top": False,
            "covered_bottom": False,
            "covered": False,
            "wetness": None,
            "style": None,
        },
        "visual_state": {
            "body_state": "covered",
            "base_outfit": None,
            "overlay": None,
            "wetness": None,
            "style": None,
            "last_non_covered_outfit": None,
            "visual_revision": 0,
            "last_change_source": None,
            "change_log": [],
        },
        "image_state": {
            "pose": None,
            "camera": None,
            "expression": None,
            "lighting": None,
            "mood": None,
            "environment": None,
            "action": None,
            "held_object": None,
            "seat_position": None,
        },
    }


def merge_scene_memory(saved: dict | None) -> dict:
    merged = _default_scene_memory()
    if not isinstance(saved, dict):
        return merged

    for key, value in saved.items():
        if isinstance(merged.get(key), dict) and isinstance(value, dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    return merged


def load_llamacpp_modelfile(modelfile_path: str) -> dict:
    path = Path(modelfile_path)
    try:
        text = path.read_text(encoding="utf-8")
    except Exception as exc:
        print(f"DEBUG: Failed to read llama.cpp modelfile {path}: {exc}", file=sys.stderr, flush=True)
        return {"path": str(path), "system_prompt": "", "parameters": {}}

    system_match = re.search(r'SYSTEM\s+"""(.*?)"""', text, re.DOTALL)
    params = {}
    for key, value in re.findall(r"^PARAMETER\s+(\S+)\s+(.+)$", text, re.MULTILINE):
        params[key] = value.strip()

    return {
        "path": str(path),
        "system_prompt": system_match.group(1) if system_match else "",
        "parameters": params,
    }


chat_history: list[dict] = []
sessions: list[dict] = []
current_session_id: str | None = None
tts_cache: dict = {}
scene_memory: dict = _default_scene_memory()
long_term_memory_cache: dict = {
    "dirty": True,
    "session_id": None,
    "message_count": -1,
    "manual_signature": "",
    "conversation_entries": [],
    "older_candidate_entries": [],
    "pinned_memory": {
        "instructions": [],
        "preferences": [],
        "facts": [],
    },
    "pinned_memory_details": {
        "instructions": [],
        "preferences": [],
        "facts": [],
    },
    "rolling_summary": [],
    "rolling_summary_details": [],
    "story_state": {
        "relationship_tone": None,
        "active_goal": None,
        "current_focus": None,
        "open_loops": [],
        "recent_promises": [],
    },
}
last_json_backup_at: dict[str, float] = {}
last_tts_cleanup_at: float = 0.0
tts_cleanup_task = None
httpx_client = None
tts_worker_start_lock = None
image_jobs: dict = {}
latest_image_job_id: str | None = None
tts_jobs: dict = {}

