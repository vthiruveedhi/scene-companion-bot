"""
utils.py - shared infrastructure helpers.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

from custom_chat_app import config, state


def maybe_snapshot_json_file(path: str | Path) -> None:
    target = Path(path)
    if not target.exists():
        return
    key = str(target.resolve())
    now = time.time()
    last = float(state.last_json_backup_at.get(key, 0.0))
    if (now - last) < config.JSON_BACKUP_INTERVAL_SECONDS:
        return

    try:
        config.JSON_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
        backup_path = config.JSON_BACKUP_DIR / f"{target.stem}-{stamp}{target.suffix}"
        shutil.copy2(target, backup_path)
        state.last_json_backup_at[key] = now
        existing = sorted(
            config.JSON_BACKUP_DIR.glob(f"{target.stem}-*{target.suffix}"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        for extra in existing[config.JSON_BACKUP_MAX_FILES:]:
            try:
                extra.unlink()
            except Exception:
                pass
    except Exception as exc:
        print(f"DEBUG: Failed to snapshot {target}: {exc}", file=sys.stderr, flush=True)


def write_json_atomic(path: str | Path, payload: object, *, backup: bool = False) -> bool:
    target = Path(path)
    temp_path = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(payload, ensure_ascii=False, indent=2)
        temp_path.write_text(serialized, encoding="utf-8")
        if backup:
            maybe_snapshot_json_file(target)
        os.replace(temp_path, target)
        return True
    except Exception as exc:
        print(f"DEBUG: Failed to write {target}: {exc}", file=sys.stderr, flush=True)
        try:
            if temp_path.exists():
                temp_path.unlink()
        except Exception:
            pass
        return False


async def retry_with_backoff(coro_func, max_retries: int = 3, initial_delay: float = 1.0):
    last_error = None
    for attempt in range(max_retries):
        try:
            return await coro_func()
        except Exception as exc:
            last_error = exc
            if attempt < max_retries - 1:
                delay = initial_delay * (2 ** attempt)
                print(
                    f"Attempt {attempt + 1}/{max_retries} failed: {exc}. Retrying in {delay}s...",
                    file=sys.stderr,
                    flush=True,
                )
                await asyncio.sleep(delay)
            else:
                print(f"All {max_retries} attempts failed. Last error: {exc}", file=sys.stderr, flush=True)

    if last_error:
        raise last_error
    raise RuntimeError("Unknown error in retry_with_backoff")
