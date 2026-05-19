import asyncio
import logging
import os
import sys
import time
import traceback
import uuid
import wave
from pathlib import Path

import numpy as np
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel


APP_DIR = Path(__file__).resolve().parent
CACHE_DIR = Path(os.getenv("TTS_TURBO_CACHE_DIR", str(APP_DIR / ".hf_cache")))
OUTPUT_DIR = Path(os.getenv("TTS_TURBO_OUTPUT_DIR", str(APP_DIR / "tts_output")))
REFERENCE_AUDIO = Path(
    os.getenv(
        "TTS_TURBO_REFERENCE_AUDIO",
        r"C:\Users\admin\AppData\Local\Programs\ComfyUI\resources\ComfyUI\input\chatterbox_demo_female_2.wav",
    )
)
NARRATION_REFERENCE_AUDIO = REFERENCE_AUDIO

for env_name, env_path in {
    "HF_HOME": CACHE_DIR,
    "TRANSFORMERS_CACHE": CACHE_DIR / "transformers",
}.items():
    os.environ.setdefault(env_name, str(env_path))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

CACHE_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("tts_turbo_worker")

app = FastAPI()

model_instance = None
model_device = None
model_lock = asyncio.Lock()
request_lock = asyncio.Lock()
conditionals_cache = {}


def get_conditionals_cache_key(audio_prompt_path: str) -> tuple[str, int, int]:
    prompt_path = Path(audio_prompt_path).resolve()
    stat = prompt_path.stat()
    return (str(prompt_path), stat.st_mtime_ns, stat.st_size)


def prepare_cached_conditionals(model, audio_prompt_path: str):
    key = get_conditionals_cache_key(audio_prompt_path)
    cached = conditionals_cache.get(key)
    if cached is None:
        model.prepare_conditionals(audio_prompt_path)
        cached = model.conds
        if len(conditionals_cache) >= 8:
            oldest_key = next(iter(conditionals_cache))
            conditionals_cache.pop(oldest_key, None)
        conditionals_cache[key] = cached
        logger.info("Prepared voice conditionals for %s", Path(audio_prompt_path).name)
    else:
        model.conds = cached
    return cached


class SynthesizeRequest(BaseModel):
    text: str
    audio_prompt_path: str | None = None


def save_wav_pcm16(path: Path, wav_tensor, sample_rate: int) -> None:
    audio = wav_tensor.squeeze().detach().cpu().numpy()
    audio = np.asarray(audio, dtype=np.float32)
    audio = np.clip(audio, -1.0, 1.0)
    pcm16 = (audio * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm16.tobytes())


def synthesize_sync(model, text: str, audio_prompt_path: str, output_path: Path) -> dict:
    import torch

    start = time.time()
    prepare_cached_conditionals(model, audio_prompt_path)
    with torch.inference_mode():
        wav = model.generate(
            text,
            audio_prompt_path=None,
            temperature=0.8,
            top_p=1.0,
            top_k=1000,
            repetition_penalty=1.15,
        )
    generate_seconds = time.time() - start
    save_wav_pcm16(output_path, wav, model.sr)
    return {
        "filename": output_path.name,
        "sample_rate": model.sr,
        "generate_seconds": round(generate_seconds, 2),
        "bytes": output_path.stat().st_size,
    }


async def get_model():
    global model_instance, model_device
    if model_instance is not None:
        return model_instance

    async with model_lock:
        if model_instance is not None:
            return model_instance

        import torch
        from chatterbox.tts_turbo import ChatterboxTurboTTS

        device = "cuda" if torch.cuda.is_available() else "cpu"
        logger.info("Loading Chatterbox Turbo on %s", device)
        start = time.time()
        model_instance = await asyncio.to_thread(ChatterboxTurboTTS.from_pretrained, device=device)
        model_device = device
        logger.info("Turbo model ready in %.2fs", time.time() - start)
        return model_instance


@app.on_event("startup")
async def startup_event():
    logger.info("Turbo worker starting")
    logger.info("Cache dir: %s", CACHE_DIR)
    logger.info("Output dir: %s", OUTPUT_DIR)
    logger.info("Reference audio: %s", REFERENCE_AUDIO)
    logger.info("Narration reference audio: %s", NARRATION_REFERENCE_AUDIO)


@app.get("/health")
async def health():
    return JSONResponse(
        {
            "status": "ok",
            "model_loaded": model_instance is not None,
            "device": model_device,
            "reference_audio_exists": REFERENCE_AUDIO.exists(),
            "output_dir": str(OUTPUT_DIR),
        }
    )


@app.post("/warmup")
async def warmup():
    try:
        model = await get_model()
        for prompt_path in dict.fromkeys((REFERENCE_AUDIO, NARRATION_REFERENCE_AUDIO)):
            if prompt_path.exists():
                await asyncio.to_thread(prepare_cached_conditionals, model, str(prompt_path))
        return JSONResponse(
            {
                "status": "ready",
                "model_loaded": model_instance is not None,
                "device": model_device,
                "cached_voices": len(conditionals_cache),
            }
        )
    except Exception as exc:
        logger.error("Warmup failed: %s", exc)
        logger.error(traceback.format_exc())
        return JSONResponse({"error": str(exc)}, status_code=500)


@app.post("/synthesize")
async def synthesize(req: SynthesizeRequest):
    text = (req.text or "").strip()
    if not text:
        return JSONResponse({"error": "text is required"}, status_code=400)

    audio_prompt = Path(req.audio_prompt_path) if req.audio_prompt_path else REFERENCE_AUDIO
    if not audio_prompt.exists():
        return JSONResponse({"error": f"Reference audio not found: {audio_prompt}"}, status_code=400)

    try:
        model = await get_model()
        output_name = f"keer_turbo_{uuid.uuid4().hex[:12]}.wav"
        output_path = OUTPUT_DIR / output_name
        async with request_lock:
            result = await asyncio.to_thread(synthesize_sync, model, text, str(audio_prompt), output_path)
        logger.info(
            "Synthesized %s bytes in %ss for %d chars",
            result["bytes"],
            result["generate_seconds"],
            len(text),
        )
        return JSONResponse(result)
    except Exception as exc:
        logger.error("Synthesis failed: %s", exc)
        logger.error(traceback.format_exc())
        return JSONResponse({"error": str(exc)}, status_code=500)
