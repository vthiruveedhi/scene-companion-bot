"""Session and chat-history persistence helpers."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from typing import Callable

from custom_chat_app import state
from custom_chat_app.utils import write_json_atomic


def copy_scene_memory(scene_memory: dict) -> dict:
    return json.loads(json.dumps(scene_memory))


def session_title_from_messages(messages: list) -> str:
    for msg in messages:
        if msg.get("role") == "user" and msg.get("content"):
            text = msg["content"].strip()
            return text[:40] + ("..." if len(text) > 40 else "")
    return "New chat"


def get_session_by_id(session_id: str):
    for session in state.sessions:
        if session.get("id") == session_id:
            return session
    return None


def ensure_session(
    default_scene_memory_factory: Callable[[], dict],
    save_sessions_fn: Callable[[], None],
):
    if state.current_session_id and get_session_by_id(state.current_session_id):
        return get_session_by_id(state.current_session_id)

    if state.sessions:
        state.current_session_id = state.sessions[0]["id"]
        return state.sessions[0]

    session = {
        "id": str(uuid.uuid4()),
        "title": "New chat",
        "created_at": time.time(),
        "updated_at": time.time(),
        "messages": [],
        "scene_memory": default_scene_memory_factory(),
    }
    state.sessions = [session]
    state.current_session_id = session["id"]
    save_sessions_fn()
    return session


def sync_globals_from_session(
    session: dict,
    *,
    merge_scene_memory_fn: Callable[[dict | None], dict],
    mark_memory_dirty_fn: Callable[[], None],
    history_limit: int = 20,
) -> None:
    state.chat_history = [
        {"role": msg["role"], "content": msg["content"]}
        for msg in session.get("messages", [])
        if msg.get("role") in ("user", "assistant") and msg.get("content")
    ][-history_limit:]
    state.scene_memory = merge_scene_memory_fn(session.get("scene_memory") or {})
    mark_memory_dirty_fn()


def save_scene_memory(
    scene_memory_file: str,
    scene_memory: dict,
    *,
    persist_current_session_fn: Callable[[], None],
    aiofiles_module,
    async_save_scene_memory_fn: Callable[[], asyncio.Future],
) -> None:
    try:
        persist_current_session_fn()
        if aiofiles_module:
            asyncio.create_task(async_save_scene_memory_fn())
        else:
            write_json_atomic(scene_memory_file, scene_memory, backup=True)
    except Exception as exc:
        print(f"DEBUG: Failed to save scene memory: {exc}", file=sys.stderr, flush=True)


async def async_save_scene_memory(scene_memory_file: str, scene_memory: dict) -> None:
    try:
        await asyncio.to_thread(lambda: write_json_atomic(scene_memory_file, scene_memory, backup=True))
    except Exception as exc:
        print(f"DEBUG: Failed to async-save scene memory: {exc}", file=sys.stderr, flush=True)


def save_sessions(sessions_file: str) -> None:
    payload = {
        "current_session_id": state.current_session_id,
        "sessions": state.sessions,
    }
    write_json_atomic(sessions_file, payload, backup=True)


def save_chat_history(history_file: str) -> None:
    write_json_atomic(history_file, state.chat_history, backup=True)


async def save_chat_history_async(history_file: str) -> None:
    await asyncio.to_thread(lambda: save_chat_history(history_file))


def persist_current_session(
    *,
    ensure_session_fn: Callable[[], dict],
    save_sessions_fn: Callable[[], None],
) -> None:
    session = ensure_session_fn()
    session["updated_at"] = time.time()
    session["scene_memory"] = copy_scene_memory(state.scene_memory)
    session["title"] = session_title_from_messages(session.get("messages", []))
    save_sessions_fn()


def append_session_message(
    role: str,
    *,
    content: str = "",
    image_url: str | None = None,
    meta: dict | None = None,
    ensure_session_fn: Callable[[], dict],
    persist_current_session_fn: Callable[[], None],
    mark_memory_dirty_fn: Callable[[], None],
):
    session = ensure_session_fn()
    entry = {
        "id": str(uuid.uuid4()),
        "role": role,
        "content": content,
        "timestamp": time.time(),
    }
    if image_url:
        entry["image_url"] = image_url
    if meta:
        entry["meta"] = meta
    session.setdefault("messages", []).append(entry)
    if role in {"user", "assistant"}:
        mark_memory_dirty_fn()
    persist_current_session_fn()
    return entry


def load_sessions(
    sessions_file: str,
    *,
    ensure_session_fn: Callable[[], dict],
    sync_globals_from_session_fn: Callable[[dict], None],
) -> None:
    if os.path.exists(sessions_file):
        try:
            with open(sessions_file, "r", encoding="utf-8") as f:
                payload = json.load(f)
            state.sessions = payload.get("sessions", [])
            state.current_session_id = payload.get("current_session_id")
        except Exception as exc:
            print(f"DEBUG: Failed to load sessions: {exc}", file=sys.stderr, flush=True)
            state.sessions = []
            state.current_session_id = None

    session = ensure_session_fn()
    sync_globals_from_session_fn(session)
