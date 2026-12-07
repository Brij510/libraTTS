"""Local FastAPI server for Libra TTS.

Run it with ./api.sh or api.bat (or: python -m uvicorn api.server:app --port 8000).

Endpoints
---------
GET  /api/health      model load state (poll this while the model downloads)
GET  /api/meta        voices, languages, styles, tags, paces, limits
POST /api/synthesize  JSON body -> audio/wav
POST /api/stream      JSON body -> chunked audio/wav (one WAV chunk per utterance)
POST /api/reload      retry loading after a failed load

Environment
-----------
LIBRA_BACKEND   auto | onnx | cuda | mlx (default: onnx)
LIBRA_MODEL     local model folder or Hugging Face repo id (default: Ekam/Libra-TTS)
LIBRA_THREADS   ONNX Runtime intra-op threads (default: let ONNX Runtime decide)
LIBRA_MAX_CHARS maximum characters per request (default: 2000)
"""

from __future__ import annotations

import io
import logging
import os
import re
import threading
import time
import traceback
import wave
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from typing import Iterator

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from libra_tts import LibraTTS

log = logging.getLogger("libra.api")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

BACKEND = os.environ.get("LIBRA_BACKEND", "onnx").strip() or "onnx"
MODEL = os.environ.get("LIBRA_MODEL") or None
_threads = os.environ.get("LIBRA_THREADS", "").strip()
THREADS = int(_threads) if _threads else None
MAX_CHARS = int(os.environ.get("LIBRA_MAX_CHARS", "2000"))

# LibraTTS generation is stateful inside the backend; serialize requests.
_synth_lock = threading.Lock()
_state_lock = threading.Lock()
_tts: LibraTTS | None = None

_status: dict = {
    "state": "starting",  # starting | loading | ready | error
    "message": "Waiting to load the model.",
    "error": None,
    "busy": False,
    "backend": BACKEND,
    "model": MODEL or "Ekam/Libra-TTS",
    "sample_rate": None,
    "load_seconds": None,
    "loaded_at": None,
}


def _update_status(**changes) -> None:
    with _state_lock:
        _status.update(changes)


def _snapshot_status() -> dict:
    with _state_lock:
        return dict(_status)


def _load_model() -> None:
    """Download (first run) and load the model in the background."""
    global _tts
    with _state_lock:
        if _status["state"] in ("loading", "ready"):
            return
        _status.update(
            state="loading",
            message="Downloading and loading the model. The first run can take a while.",
            error=None,
            load_seconds=None,
            loaded_at=None,
        )
    log.info("Loading Libra TTS (backend=%s, model=%s)", BACKEND, _status["model"])
    t0 = time.perf_counter()
    try:
        tts = LibraTTS(MODEL, backend=BACKEND, threads=THREADS)
        elapsed = round(time.perf_counter() - t0, 2)
        _tts = tts
        _update_status(
            state="ready",
            message="Model ready.",
            error=None,
            sample_rate=tts.sample_rate,
            load_seconds=elapsed,
            loaded_at=datetime.now().isoformat(timespec="seconds"),
        )
        log.info(
            "Model ready in %.1fs: %d voices, %d languages, %d styles",
            elapsed, len(tts.voices), len(tts.languages), len(tts.styles),
        )
    except Exception as exc:  # noqa: BLE001 - surfaced to the client
        log.error("Model load failed:\n%s", traceback.format_exc())
        _update_status(
            state="error",
            message="The model could not be loaded.",
            error=f"{type(exc).__name__}: {exc}",
            sample_rate=None,
        )


def _start_loading() -> None:
    threading.Thread(target=_load_model, name="libra-load", daemon=True).start()


@asynccontextmanager
async def lifespan(_: FastAPI):
    _start_loading()
    yield


app = FastAPI(
    title="Libra TTS local API",
    description="Text-to-speech with Libra TTS, running locally on ONNX Runtime.",
    version="0.1.0",
    lifespan=lifespan,
)

# The web UI is served from its own small static server, so allow local origins.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "Content-Disposition",
        "X-Audio-Seconds",
        "X-Backend",
        "X-Sample-Rate",
        "X-Generation-Seconds",
    ],
)


class SynthRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_CHARS)
    voice: str | None = Field(default=None, description="e.g. nina; default voice when omitted")
    lang: str = Field(default="auto", description="ISO code or 'auto' (detect per sentence)")
    style: str | None = Field(default=None, description="e.g. warm, whispering, dramatic")
    pace: str | None = Field(default=None, description="slow or fast; needs a style")
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    temperature: float | None = Field(default=None, ge=0.05, le=2.0)
    gap: float = Field(default=0.3, ge=0.0, le=2.0, description="pause between utterances, seconds")
    chunk: str = Field(
        default="sentence",
        description="stream chunking: 'sentence' (play as each sentence is ready) or 'utterance' (model-native groups)",
        pattern="^(sentence|utterance)$",
    )


def _ready_tts() -> LibraTTS:
    status = _snapshot_status()
    if status["state"] != "ready" or _tts is None:
        detail = status["error"] if status["state"] == "error" else status["message"]
        raise HTTPException(status_code=503, detail=detail or "Model is not ready.")
    return _tts


@app.get("/", include_in_schema=False)
def index():
    return RedirectResponse("/docs")


@app.get("/api/health")
def health():
    status = _snapshot_status()
    if status["state"] != "error":
        status.pop("error", None)
    return status


@app.get("/api/meta")
def meta():
    tts = _ready_tts()
    languages = [
        {"code": code, "name": info.get("name", code)}
        for code, info in sorted(tts.cfg.languages.items())
    ]
    return {
        "voices": tts.voices,
        "default_voice": tts.cfg.default_voice,
        "languages": languages,
        "styles": tts.styles,
        "paces": list(tts.cfg.paces),
        "tags": tts.tags,
        "sample_rate": tts.sample_rate,
        "backend": tts.backend_name,
        "text_limit": MAX_CHARS,
        "stream_endpoint": "/api/stream",
        "stream_chunk_modes": ["sentence", "utterance"],
    }


@app.post("/api/synthesize")
def synthesize(req: SynthRequest):
    tts = _ready_tts()
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Text is empty.")

    sampling = None
    if req.temperature is not None:
        sampling = replace(
            tts.cfg.sampling,
            temperature=req.temperature,
            sub_temperature=req.temperature,
        )

    voice = req.voice or tts.cfg.default_voice
    with _synth_lock:
        _update_status(busy=True)
        try:
            t0 = time.perf_counter()
            audio = tts.synthesize(
                text,
                voice=voice,
                lang=req.lang,
                style=req.style,
                pace=req.pace,
                seed=req.seed,
                sampling=sampling,
                gap=req.gap,
            )
            generation_seconds = time.perf_counter() - t0
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            log.error("Synthesis failed:\n%s", traceback.format_exc())
            raise HTTPException(status_code=500, detail=f"Synthesis failed: {exc}") from exc
        finally:
            _update_status(busy=False)

    if audio.size == 0:
        raise HTTPException(
            status_code=400,
            detail="No speech was produced. Try a longer text or another voice/style.",
        )

    buffer = io.BytesIO()
    import soundfile as sf

    sf.write(buffer, audio, tts.sample_rate, format="WAV", subtype="PCM_16")
    wav = buffer.getvalue()

    audio_seconds = len(audio) / tts.sample_rate
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    filename = f"libra-{voice}-{stamp}.wav"
    headers = {
        "Content-Disposition": f'inline; filename="{filename}"',
        "Cache-Control": "no-store",
        "X-Audio-Seconds": f"{audio_seconds:.2f}",
        "X-Backend": tts.backend_name,
        "X-Sample-Rate": str(tts.sample_rate),
        "X-Generation-Seconds": f"{generation_seconds:.2f}",
    }
    log.info(
        "Synthesized %d chars -> %.1fs audio in %.1fs (voice=%s, lang=%s, style=%s)",
        len(text), audio_seconds, generation_seconds, voice, req.lang, req.style,
    )
    return Response(content=wav, media_type="audio/wav", headers=headers)


def _wav_chunk(samples: np.ndarray, sample_rate: int) -> bytes:
    pcm = np.clip(samples, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm.tobytes())
    return buffer.getvalue()


_SENTENCE_END = ".!?…。！？।"
_CLOSERS = "\"'”’)]}»"
_ABBREVIATIONS = {
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "mt", "no", "vs", "etc",
    "e.g", "i.e", "inc", "ltd", "co", "fig", "approx", "dept", "est", "min", "max",
}


def split_sentences(text: str) -> list[str]:
    """Split a script into sentences so a stream can start after the first one."""
    pieces: list[str] = []
    start = 0
    index = 0
    length = len(text)
    in_quote = False
    while index < length:
        char = text[index]
        if char in "\"'":
            in_quote = not in_quote
        if char in _SENTENCE_END and not in_quote:
            end = index + 1
            while end < length and text[end] in _CLOSERS:
                end += 1
            head = text[start:end].strip()
            word = re.split(r"[\s(\[\"'“‘]", head.rstrip(_SENTENCE_END))[-1].lower()
            abbreviation = word in _ABBREVIATIONS
            boundary = end >= length or text[end].isspace() or char in "。！？।"
            if head and boundary and not abbreviation:
                pieces.append(head)
                start = end
                index = end
                continue
        index += 1
    tail = text[start:].strip()
    if tail:
        pieces.append(tail)
    return pieces


def _stream_segments(req: SynthRequest, tts: LibraTTS) -> list[tuple[str, str]]:
    """(language, text) segments to synthesize, in order."""
    text = req.text.strip()
    if req.chunk == "utterance":
        from libra_tts.frontend import language_runs

        runs = language_runs(text) if req.lang == "auto" else [(req.lang, text)]
        return [(lg, u) for lg, t in runs for u in tts.front.utterances(t, lg)]
    from libra_tts.frontend import language_runs

    segments: list[tuple[str, str]] = []
    for sentence in split_sentences(text):
        if req.lang == "auto":
            segments.extend(language_runs(sentence))
        else:
            segments.append((req.lang, sentence))
    return segments


def _stream_wav(req: SynthRequest, tts: LibraTTS, sampling) -> Iterator[bytes]:
    """One self-contained WAV chunk per sentence, sent as soon as that sentence is synthesized."""
    from libra_tts.api import end_run_on
    from libra_tts.prompt import build_prompt

    try:
        segments = _stream_segments(req, tts)
    except (ImportError, ValueError) as exc:
        log.error("Could not prepare the stream: %s", exc)
        return

    voice = req.voice or tts.cfg.default_voice
    instruction = tts.cfg.style_text(req.style, req.pace)
    style_ids = tts.tok.encode_style(instruction) if instruction else None
    s = sampling or tts.cfg.sampling
    pause = np.zeros(int(req.gap * tts.sample_rate), np.float32)

    t0 = time.perf_counter()
    total = 0
    with _synth_lock:
        _update_status(busy=True)
        try:
            for i, (lg, u) in enumerate(segments):
                prompt = build_prompt(tts.cfg, tts.front.encode(u, lg), voice, lg, style_ids)
                est = len(u) / tts.cfg.language(lg)["chars_per_second"] * tts.cfg.frame_rate
                cap = min(tts.cfg.max_frames, int(est * 2.5) + 75)
                seed = (req.seed * 1000003 + 7919 * i) & 0x7FFFFFFF
                codes = tts.backend.generate(prompt, seed, cap, s)
                chunk = end_run_on(tts.backend.decode(codes), est, tts.sample_rate, tts.cfg.frame_rate)
                if chunk.size:
                    total += len(chunk)
                    yield _wav_chunk(chunk, tts.sample_rate)
                    log.info("stream chunk %d/%d sent after %.1fs", i + 1, len(segments), time.perf_counter() - t0)
                if i + 1 < len(segments):
                    total += len(pause)
                    yield _wav_chunk(pause, tts.sample_rate)
        except Exception as exc:  # noqa: BLE001 - the stream is already open
            log.error("Streamed synthesis failed:\n%s", traceback.format_exc())
        finally:
            _update_status(busy=False)
            log.info(
                "Streamed %d chars -> %.1fs audio in %.1fs (voice=%s, lang=%s, style=%s)",
                len(req.text.strip()), total / tts.sample_rate, time.perf_counter() - t0,
                voice, req.lang, req.style,
            )


@app.post("/api/stream")
def stream(req: SynthRequest):
    """Chunked audio/wav: the first bytes arrive after the first sentence, not the whole script."""
    tts = _ready_tts()
    if not req.text.strip():
        raise HTTPException(status_code=422, detail="Text is empty.")
    if req.pace and not req.style:
        raise HTTPException(status_code=400, detail="pace needs a style, e.g. style='calm', pace='slow'")
    sampling = None
    if req.temperature is not None:
        sampling = replace(
            tts.cfg.sampling,
            temperature=req.temperature,
            sub_temperature=req.temperature,
        )
    voice = req.voice or tts.cfg.default_voice
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    headers = {
        "Content-Disposition": f'inline; filename="libra-{voice}-{stamp}.wav"',
        "Cache-Control": "no-store",
        "X-Accel-Buffering": "no",
        "X-Backend": tts.backend_name,
        "X-Sample-Rate": str(tts.sample_rate),
        "X-Stream": "wav-chunks",
        "X-Chunk-Mode": req.chunk,
    }
    log.info(
        "Streaming %d chars (voice=%s, lang=%s, style=%s, chunk=%s)",
        len(req.text.strip()), voice, req.lang, req.style, req.chunk,
    )
    return StreamingResponse(_stream_wav(req, tts, sampling), media_type="audio/wav", headers=headers)


@app.post("/api/reload")
def reload_model():
    status = _snapshot_status()
    if status["state"] == "loading":
        raise HTTPException(status_code=409, detail="The model is already loading.")
    if status["state"] == "ready":
        return {"state": "ready", "message": "Model is already loaded."}
    global _tts
    _tts = None
    _start_loading()
    return {"state": "loading", "message": "Reloading the model."}
