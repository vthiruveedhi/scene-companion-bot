"""
models.py — Pydantic request models for the chat app API.
"""
from pydantic import BaseModel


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
    value: str | None = None
    target: str | None = None
