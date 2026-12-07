"""Local FastAPI server for accurate, slow speech-to-text.

Run it with ./api.sh or api.bat (or: python -m uvicorn api.server:app --port 8010).

Endpoints
---------
GET  /api/health      model load state (poll this while the model downloads)
GET  /api/meta        model, languages, tasks, timestamp modes and limits
POST /api/transcribe  multipart audio file -> transcript JSON
POST /api/reload      retry loading after a failed load

Environment
-----------
STT_MODEL          Hugging Face repo id or local folder (default: openai/whisper-large-v3-turbo)
STT_DEVICE         auto | cpu | cuda | cuda:0 | ... (default: auto)
STT_DTYPE          auto | float16 | float32 | bfloat16 (default: auto; cuda -> float16)
STT_BATCH_SIZE     pipeline batch size (default: 1, accuracy-first)
STT_CHUNK_LENGTH   chunked long-form window in seconds; 0 = sequential (default: 30)
STT_MAX_UPLOAD_MB  upload limit in megabytes (default: 200)
STT_LANGUAGE       default language: auto or an ISO code (default: auto)
STT_TASK           default task: transcribe | translate (default: transcribe)
STT_PARTIAL_INTERVAL seconds between live partial decodes (default: 2.5)
STT_VAD_THRESHOLD  normalized RMS gate, 0..1 (default: 0.01)
STT_SILENCE_MS     trailing silence that ends a live phrase (default: 800)
STT_MAX_SEGMENT_S  hard cap for one live phrase (default: 28)
"""

from __future__ import annotations

import io
import logging
import math
import os
import threading
import time
import traceback
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from .live import LiveSession

log = logging.getLogger("stt.api")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

# ---------------------------------------------------------------- settings

DEFAULT_MODEL = "openai/whisper-large-v3-turbo"
MODEL_ID = os.environ.get("STT_MODEL", "").strip() or DEFAULT_MODEL
MODEL_PARAMETERS = "809M"
SAMPLE_RATE = 16000
TASKS = ("transcribe", "translate")
TIMESTAMP_MODES = ("none", "sentence", "word")

# Whisper's tokenizer carries 100 language codes. The model card describes
# "99 languages"; Cantonese (yue) is the extra token in the multilingual model.
LANGUAGES: dict[str, str] = {
    "en": "english",
    "zh": "chinese",
    "de": "german",
    "es": "spanish",
    "ru": "russian",
    "ko": "korean",
    "fr": "french",
    "ja": "japanese",
    "pt": "portuguese",
    "tr": "turkish",
    "pl": "polish",
    "ca": "catalan",
    "nl": "dutch",
    "ar": "arabic",
    "sv": "swedish",
    "it": "italian",
    "id": "indonesian",
    "hi": "hindi",
    "fi": "finnish",
    "vi": "vietnamese",
    "he": "hebrew",
    "uk": "ukrainian",
    "el": "greek",
    "ms": "malay",
    "cs": "czech",
    "ro": "romanian",
    "da": "danish",
    "hu": "hungarian",
    "ta": "tamil",
    "no": "norwegian",
    "th": "thai",
    "ur": "urdu",
    "hr": "croatian",
    "bg": "bulgarian",
    "lt": "lithuanian",
    "la": "latin",
    "mi": "maori",
    "ml": "malayalam",
    "cy": "welsh",
    "sk": "slovak",
    "te": "telugu",
    "fa": "persian",
    "lv": "latvian",
    "bn": "bengali",
    "sr": "serbian",
    "az": "azerbaijani",
    "sl": "slovenian",
    "kn": "kannada",
    "et": "estonian",
    "mk": "macedonian",
    "br": "breton",
    "eu": "basque",
    "is": "icelandic",
    "hy": "armenian",
    "ne": "nepali",
    "mn": "mongolian",
    "bs": "bosnian",
    "kk": "kazakh",
    "sq": "albanian",
    "sw": "swahili",
    "gl": "galician",
    "mr": "marathi",
    "pa": "punjabi",
    "si": "sinhala",
    "km": "khmer",
    "sn": "shona",
    "yo": "yoruba",
    "so": "somali",
    "af": "afrikaans",
    "oc": "occitan",
    "ka": "georgian",
    "be": "belarusian",
    "tg": "tajik",
    "sd": "sindhi",
    "gu": "gujarati",
    "am": "amharic",
    "yi": "yiddish",
    "lo": "lao",
    "uz": "uzbek",
    "fo": "faroese",
    "ht": "haitian creole",
    "ps": "pashto",
    "tk": "turkmen",
    "nn": "nynorsk",
    "mt": "maltese",
    "sa": "sanskrit",
    "lb": "luxembourgish",
    "my": "myanmar",
    "bo": "tibetan",
    "tl": "tagalog",
    "mg": "malagasy",
    "as": "assamese",
    "tt": "tatar",
    "haw": "hawaiian",
    "ln": "lingala",
    "ha": "hausa",
    "ba": "bashkir",
    "jw": "javanese",
    "su": "sundanese",
    "yue": "cantonese",
}

LANGUAGE_BY_NAME = {name.lower(): code for code, name in LANGUAGES.items()}


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        log.warning("Ignoring invalid %s=%r; using %s.", name, raw, default)
        return default
    return value if math.isfinite(value) else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        log.warning("Ignoring invalid %s=%r; using %s.", name, raw, default)
        return default


def _env_choice(name: str, default: str, choices: tuple[str, ...]) -> str:
    value = os.environ.get(name, "").strip().lower() or default
    if value not in choices:
        log.warning("Ignoring invalid %s=%r; using %s.", name, value, default)
        return default
    return value


STT_DEVICE = os.environ.get("STT_DEVICE", "auto").strip().lower() or "auto"
STT_DTYPE = os.environ.get("STT_DTYPE", "auto").strip().lower() or "auto"
BATCH_SIZE = max(1, _env_int("STT_BATCH_SIZE", 1))
CHUNK_LENGTH = min(30.0, max(0.0, _env_float("STT_CHUNK_LENGTH", 30.0)))
MAX_UPLOAD_MB = max(1, _env_int("STT_MAX_UPLOAD_MB", 200))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
DEFAULT_LANGUAGE = os.environ.get("STT_LANGUAGE", "auto").strip().lower() or "auto"
if DEFAULT_LANGUAGE != "auto" and DEFAULT_LANGUAGE not in LANGUAGES:
    log.warning("Ignoring unsupported STT_LANGUAGE=%r; using auto.", DEFAULT_LANGUAGE)
    DEFAULT_LANGUAGE = "auto"
DEFAULT_TASK = _env_choice("STT_TASK", "transcribe", TASKS)
PARTIAL_INTERVAL = max(0.4, min(10.0, _env_float("STT_PARTIAL_INTERVAL", 2.5)))
VAD_THRESHOLD = max(0.0005, min(0.5, _env_float("STT_VAD_THRESHOLD", 0.01)))
LIVE_SILENCE_MS = max(300, min(3000, _env_int("STT_SILENCE_MS", 800)))
LIVE_MAX_SEGMENT_S = max(5, min(28, _env_int("STT_MAX_SEGMENT_S", 28)))

SUPPORTED_FORMATS = [
    "wav", "flac", "ogg", "oga", "opus", "mp3", "m4a", "aac",
    "wma", "aiff", "aif", "caf", "webm", "mp4", "m4b", "amr", "3gp",
]

# Whisper inference is memory-hungry and not re-entrant in the pipeline:
# serialize requests. A second request waits for the first to finish.
_infer_lock = threading.Lock()
_load_lock = threading.Lock()
_state_lock = threading.Lock()
_pipe: Any | None = None

_status: dict[str, Any] = {
    "state": "starting",  # starting | loading | ready | error
    "message": "Waiting to load the model.",
    "error": None,
    "busy": False,
    "model": MODEL_ID,
    "device": STT_DEVICE,
    "dtype": STT_DTYPE,
    "load_seconds": None,
    "loaded_at": None,
}


def _update_status(**changes: Any) -> None:
    with _state_lock:
        _status.update(changes)


def _snapshot_status() -> dict[str, Any]:
    with _state_lock:
        return dict(_status)


# --------------------------------------------------------------- runtime


def _resolve_runtime() -> tuple[str, Any]:
    """Resolve the torch device and dtype from the environment settings."""
    import torch

    device = STT_DEVICE
    if device == "auto":
        device = "cuda:0" if torch.cuda.is_available() else "cpu"
    if device.startswith("cuda") and not torch.cuda.is_available():
        raise RuntimeError(
            "STT_DEVICE requests CUDA, but this PyTorch build cannot see a CUDA device."
        )

    dtype_name = STT_DTYPE
    if dtype_name in ("auto", "default"):
        dtype_name = "float16" if device.startswith("cuda") else "float32"
    aliases = {
        "fp16": "float16",
        "half": "float16",
        "fp32": "float32",
        "float": "float32",
        "bf16": "bfloat16",
    }
    dtype_name = aliases.get(dtype_name, dtype_name)
    dtypes = {
        "float16": torch.float16,
        "float32": torch.float32,
        "bfloat16": torch.bfloat16,
    }
    if dtype_name not in dtypes:
        raise RuntimeError(
            f"Unsupported STT_DTYPE={STT_DTYPE!r}. Use auto, float16, float32 or bfloat16."
        )
    dtype = dtypes[dtype_name]
    if device == "cpu" and dtype is torch.float16:
        raise RuntimeError(
            "float16 is not supported for CPU inference here. Use STT_DTYPE=auto or float32."
        )
    return device, dtype


def _load_model() -> None:
    """Download (first run) and load Whisper in the background."""
    global _pipe
    with _load_lock:
        with _state_lock:
            if _status["state"] in ("loading", "ready"):
                return
            _status.update(
                state="loading",
                message="Downloading and loading Whisper. The first run can take a while.",
                error=None,
                load_seconds=None,
                loaded_at=None,
            )

        log.info("Loading %s (device=%s, dtype=%s)", MODEL_ID, STT_DEVICE, STT_DTYPE)
        started = time.perf_counter()
        try:
            import torch
            from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

            device, dtype = _resolve_runtime()
            dtype_label = str(dtype).replace("torch.", "")

            model = AutoModelForSpeechSeq2Seq.from_pretrained(
                MODEL_ID,
                torch_dtype=dtype,
                low_cpu_mem_usage=True,
                use_safetensors=True,
            )
            model.to(device)

            processor = AutoProcessor.from_pretrained(MODEL_ID)

            pipe_kwargs: dict[str, Any] = {
                "task": "automatic-speech-recognition",
                "model": model,
                "tokenizer": processor.tokenizer,
                "feature_extractor": processor.feature_extractor,
                "torch_dtype": dtype,
                "device": device,
            }
            if CHUNK_LENGTH > 0:
                pipe_kwargs["chunk_length_s"] = CHUNK_LENGTH
                # Accuracy over latency: batching stays at 1 unless the operator
                # explicitly raises STT_BATCH_SIZE.
                pipe_kwargs["batch_size"] = BATCH_SIZE

            pipe = pipeline(**pipe_kwargs)
            elapsed = round(time.perf_counter() - started, 2)

            _pipe = pipe
            _update_status(
                state="ready",
                message="Model ready.",
                error=None,
                device=device,
                dtype=dtype_label,
                load_seconds=elapsed,
                loaded_at=datetime.now().isoformat(timespec="seconds"),
            )
            log.info(
                "Model ready in %.1fs on %s (%s, batch=%d, chunk=%ss)",
                elapsed, device, dtype_label, BATCH_SIZE, CHUNK_LENGTH or "off",
            )
        except Exception as exc:  # noqa: BLE001 - surfaced to the client
            log.error("Model load failed:\n%s", traceback.format_exc())
            _update_status(
                state="error",
                message="The model could not be loaded.",
                error=f"{type(exc).__name__}: {exc}",
            )


def _start_loading() -> None:
    threading.Thread(target=_load_model, name="whisper-load", daemon=True).start()


@asynccontextmanager
async def lifespan(_: FastAPI):
    _start_loading()
    yield


app = FastAPI(
    title="Whisper STT local API",
    description=(
        "Accurate local speech-to-text with openai/whisper-large-v3-turbo. "
        "Transcribe or translate audio, optionally with sentence or word timestamps."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

# The web UI is served from a separate static server, so allow local origins.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Model-Seconds", "X-Audio-Seconds", "X-Model"],
)


def _ready_pipe() -> Any:
    status = _snapshot_status()
    if status["state"] != "ready" or _pipe is None:
        detail = status["error"] if status["state"] == "error" else status["message"]
        raise HTTPException(status_code=503, detail=detail or "Model is not ready.")
    return _pipe


def _language_code(value: str | None) -> str | None:
    """Normalise a Whisper language name or ISO code to an ISO code."""
    if not value:
        return None
    token = str(value).strip().lower()
    if token in LANGUAGES:
        return token
    return LANGUAGE_BY_NAME.get(token)


def _language_display(code: str | None) -> str:
    if not code:
        return "Unknown"
    name = LANGUAGES.get(code)
    if not name:
        return code
    return " ".join(word.capitalize() for word in name.split())


def _detect_language(pipe: Any, audio: np.ndarray) -> str | None:
    """Ask Whisper's generation head for the ISO language token.

    Some Transformers 4.x versions do not reliably surface the language token
    through the ASR pipeline for every chunking/timestamp combination.  This
    helper is only used for automatic language detection, and it deliberately
    fails soft: if detection is unavailable we return None and the UI shows
    Unknown.
    """
    try:
        import torch

        generation_config = pipe.model.generation_config
        if not hasattr(generation_config, "lang_to_id"):
            return None
        inputs = pipe.feature_extractor(
            audio,
            sampling_rate=SAMPLE_RATE,
            return_tensors="pt",
            return_attention_mask=True,
        )
        input_features = inputs.input_features.to(
            device=pipe.model.device,
            dtype=pipe.model.dtype,
        )
        with torch.inference_mode():
            language_ids = pipe.model.detect_language(input_features=input_features)
        id_to_token = {int(token_id): token for token, token_id in generation_config.lang_to_id.items()}
        token = id_to_token.get(int(language_ids[0].item()), "")
        return token.strip("<|>").split(".")[0] or None
    except Exception as exc:  # noqa: BLE001 - language display is non-critical
        log.debug("Automatic language display could not be detected: %s", exc)
        return None


# ------------------------------------------------------------- audio input


class AudioDecodeError(ValueError):
    """Raised when an uploaded file cannot be turned into 16 kHz mono audio."""


def _resample_16k(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    from math import gcd

    from scipy.signal import resample_poly

    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim == 2:
        # soundfile gives (frames, channels); collapse to mono.
        audio = audio.mean(axis=1)
    audio = np.asarray(audio, dtype=np.float32).reshape(-1)
    if audio.size == 0:
        raise AudioDecodeError("The audio stream is empty.")
    audio = np.nan_to_num(audio, nan=0.0, posinf=0.0, neginf=0.0)
    if sample_rate != SAMPLE_RATE:
        divisor = gcd(int(sample_rate), SAMPLE_RATE)
        audio = resample_poly(audio, SAMPLE_RATE // divisor, int(sample_rate) // divisor)
    audio = np.clip(audio, -1.0, 1.0)
    return np.ascontiguousarray(audio, dtype=np.float32)


def _decode_with_soundfile(data: bytes) -> tuple[np.ndarray, int]:
    import soundfile as sf

    audio, sample_rate = sf.read(io.BytesIO(data), dtype="float32", always_2d=False)
    return audio, int(sample_rate)


def _decode_with_av(data: bytes) -> tuple[np.ndarray, int]:
    import av

    pieces: list[np.ndarray] = []
    sample_rate: int | None = None
    with av.open(io.BytesIO(data)) as container:
        if not container.streams.audio:
            raise AudioDecodeError("The file does not contain an audio stream.")
        stream = container.streams.audio[0]
        sample_rate = int(stream.rate or 0) or None
        # Decode every input format to planar float mono; resampling to 16 kHz
        # is done once in NumPy with scipy, as required for consistency.
        resampler = av.AudioResampler(format="fltp", layout="mono")
        for frame in container.decode(stream):
            if frame.sample_rate:
                sample_rate = int(frame.sample_rate)
            for converted in resampler.resample(frame):
                pieces.append(converted.to_ndarray().reshape(-1))
        for converted in resampler.resample(None):
            pieces.append(converted.to_ndarray().reshape(-1))

    if not pieces:
        raise AudioDecodeError("No audio frames could be decoded from the file.")
    return np.concatenate(pieces).astype(np.float32, copy=False), sample_rate or SAMPLE_RATE


def decode_audio(data: bytes) -> np.ndarray:
    """Decode common audio formats to mono float32 at 16 kHz.

    libsndfile (soundfile) covers WAV/FLAC/OGG and friends. PyAV is the
    fallback for compressed containers libsndfile cannot open (MP3/M4A/...),
    so ffmpeg does not have to be installed on the system.
    """
    if not data:
        raise AudioDecodeError("The uploaded file is empty.")

    audio: np.ndarray | None = None
    sample_rate = SAMPLE_RATE
    soundfile_error: Exception | None = None
    try:
        audio, sample_rate = _decode_with_soundfile(data)
    except Exception as exc:  # noqa: BLE001 - libsndfile raises several types
        soundfile_error = exc

    if audio is None:
        try:
            audio, sample_rate = _decode_with_av(data)
        except AudioDecodeError:
            raise
        except Exception as exc:  # noqa: BLE001
            detail = f" ({soundfile_error})" if soundfile_error else ""
            raise AudioDecodeError(
                "Could not decode this audio file. Supported formats include "
                "WAV, FLAC, OGG, MP3, M4A and AAC." + detail
            ) from exc

    return _resample_16k(audio, sample_rate)


# --------------------------------------------------------------- inference


def build_generate_kwargs(language: str | None, task: str, timestamps: str = "none") -> dict[str, Any]:
    """Whisper generation parameters, following the model card.

    The model card recommends this robust decoding setup for Whisper
    large-v3-turbo: greedy decoding plus temperature fallback and the
    compression/log-probability/no-speech guards. It is deliberately kept in
    one place so it can be tuned or disabled without touching the request
    plumbing.

    Whisper's target window is 448 positions.  With no timestamps, Transformers
    prepends four decoder tokens: start-of-transcript, language, task and
    no-timestamps.  With sentence/word timestamps the no-timestamps token is
    omitted, leaving three.  `max_new_tokens` must leave room for that prefix.
    `return_timestamps` itself is intentionally not included here: the
    Transformers pipeline takes it as its own call argument, not as a generate
    kwarg.  `language` is only added when it is forced; otherwise Whisper
    performs automatic language detection.
    """
    prompt_tokens = 4 if timestamps == "none" else 3
    kwargs: dict[str, Any] = {
        "task": task,
        "max_new_tokens": 448 - prompt_tokens,
        "num_beams": 1,
        "condition_on_prev_tokens": False,
        "compression_ratio_threshold": 1.35,
        "temperature": (0.0, 0.2, 0.4, 0.6, 0.8, 1.0),
        "logprob_threshold": -1.0,
        "no_speech_threshold": 0.6,
    }
    if language:
        kwargs["language"] = language
    return kwargs


def _segments_from_chunks(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []
    for chunk in chunks:
        text = str(chunk.get("text", "")).strip()
        stamp = chunk.get("timestamp")
        start: float | None = None
        end: float | None = None
        if isinstance(stamp, (list, tuple)) and len(stamp) == 2:
            start = None if stamp[0] is None else round(float(stamp[0]), 2)
            end = None if stamp[1] is None else round(float(stamp[1]), 2)
        if not text and start is None:
            continue
        segments.append({"text": text, "start": start, "end": end})
    return segments


def _transcribe_sync(
    data: bytes,
    language: str | None,
    task: str,
    timestamps: str,
    chunk_length: float,
) -> dict[str, Any]:
    pipe = _ready_pipe()
    started = time.perf_counter()
    audio = decode_audio(data)
    duration = round(len(audio) / SAMPLE_RATE, 2)

    call_kwargs: dict[str, Any] = {
        "return_language": True,
        "chunk_length_s": chunk_length,
        "generate_kwargs": build_generate_kwargs(language, task, timestamps),
    }
    if timestamps == "sentence":
        call_kwargs["return_timestamps"] = True
    elif timestamps == "word":
        call_kwargs["return_timestamps"] = "word"

    with _infer_lock:
        _update_status(busy=True)
        try:
            import torch

            with torch.inference_mode():
                result = pipe(audio, **call_kwargs)
        finally:
            _update_status(busy=False)

    text = str(result.get("text", "")).strip()
    chunks = result.get("chunks") or []

    detected: str | None = None
    if chunks and isinstance(chunks[0], dict):
        detected = _language_code(chunks[0].get("language"))
    if detected is None and language is None:
        detected = _detect_language(pipe, audio)
    if detected is None:
        detected = language  # forced language, or None when auto detection failed

    processing = round(time.perf_counter() - started, 2)

    status = _snapshot_status()
    payload: dict[str, Any] = {
        "text": text,
        "language": detected or "unknown",
        "language_name": _language_display(detected),
        "task": task,
        "duration_seconds": duration,
        "processing_seconds": processing,
        "model": MODEL_ID,
        "device": status.get("device") or STT_DEVICE,
        "segments": _segments_from_chunks(chunks) if timestamps != "none" else [],
    }
    log.info(
        "Transcribed %.1fs audio in %.1fs (lang=%s, task=%s, timestamps=%s, chars=%d)",
        duration, processing, payload["language"], task, timestamps, len(text),
    )
    return payload


# --------------------------------------------------------------- endpoints


@app.get("/", include_in_schema=False)
def index():
    return RedirectResponse("/docs")


@app.get("/api/health")
def health():
    return _snapshot_status()


@app.get("/api/meta")
def meta():
    status = _snapshot_status()
    timestamp_modes = ["none", "sentence"]
    if _pipe is not None and getattr(_pipe.model.config, "alignment_heads", None):
        timestamp_modes.append("word")
    languages = [
        {"code": code, "name": _language_display(code)}
        for code in LANGUAGES
    ]
    languages.sort(key=lambda item: item["name"])
    return {
        "model": MODEL_ID,
        "parameters": MODEL_PARAMETERS,
        "architecture": "Whisper large-v3-turbo (pruned large-v3, 4 decoder layers)",
        "license": "MIT",
        "languages": languages,
        "language_count": len(languages),
        "tasks": list(TASKS),
        "timestamp_modes": timestamp_modes,
        "sample_rate": SAMPLE_RATE,
        "device": status.get("device") or STT_DEVICE,
        "dtype": status.get("dtype") or STT_DTYPE,
        "max_upload_mb": MAX_UPLOAD_MB,
        "max_upload_bytes": MAX_UPLOAD_BYTES,
        "chunk_length": CHUNK_LENGTH,
        "batch_size": BATCH_SIZE,
        "defaults": {"language": DEFAULT_LANGUAGE, "task": DEFAULT_TASK},
        "supported_formats": SUPPORTED_FORMATS,
        "endpoints": {
            "health": "/api/health",
            "meta": "/api/meta",
            "transcribe": "/api/transcribe",
            "reload": "/api/reload",
            "live": "/ws/transcribe",
            "docs": "/docs",
        },
        "live": {
            "transport": "WebSocket binary frames, 16-bit signed little-endian mono PCM",
            "events": ["ready", "partial", "final", "status", "error"],
            "partials_default": False,
            "partial_interval_s": PARTIAL_INTERVAL,
            "vad_threshold": VAD_THRESHOLD,
            "silence_ms": LIVE_SILENCE_MS,
            "max_segment_s": LIVE_MAX_SEGMENT_S,
            "note": "Turbo live mode is best on a GPU; partials add CPU load.",
        },
    }


@app.post("/api/transcribe")
async def transcribe(
    file: UploadFile = File(..., description="Audio file (WAV, FLAC, OGG, MP3, M4A, ...)"),
    language: str = Form("auto", description="'auto' or an ISO language code such as 'en'"),
    task: str = Form("transcribe", description="transcribe or translate (to English)"),
    timestamps: str = Form("none", description="none, sentence or word"),
    chunk_length: float | None = Form(
        None,
        description="Long-form chunk window in seconds (0 = sequential); defaults to the server setting",
    ),
):
    _ready_pipe()

    task = (task or DEFAULT_TASK).strip().lower()
    if task not in TASKS:
        raise HTTPException(status_code=400, detail="task must be 'transcribe' or 'translate'.")
    if (timestamps or "none").strip().lower() == "word" and not getattr(_pipe.model.config, "alignment_heads", None):
        raise HTTPException(
            status_code=400,
            detail="This Whisper checkpoint does not include alignment heads for word timestamps.",
        )

    timestamps = (timestamps or "none").strip().lower()
    if timestamps not in TIMESTAMP_MODES:
        raise HTTPException(status_code=400, detail="timestamps must be 'none', 'sentence' or 'word'.")

    language = (language or DEFAULT_LANGUAGE).strip().lower()
    if language == "auto":
        forced_language = None
    else:
        forced_language = _language_code(language)
        if forced_language is None:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Unsupported language code {language!r}. Use 'auto' or one of the "
                    "Whisper language codes returned by /api/meta."
                ),
            )

    if chunk_length is None:
        effective_chunk = CHUNK_LENGTH
    else:
        effective_chunk = float(chunk_length)
        if not math.isfinite(effective_chunk) or effective_chunk < 0 or effective_chunk > 30:
            raise HTTPException(
                status_code=400,
                detail="chunk_length must be between 0 and 30 seconds (0 = sequential decoding).",
            )

    if not file or not file.filename:
        raise HTTPException(status_code=400, detail="Attach an audio file in the 'file' field.")

    payload = bytearray()
    while True:
        block = await file.read(1024 * 1024)
        if not block:
            break
        payload.extend(block)
        if len(payload) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"File is too large. The limit is {MAX_UPLOAD_MB} MB.",
            )
    if not payload:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    try:
        result = await run_in_threadpool(
            _transcribe_sync,
            bytes(payload),
            forced_language,
            task,
            timestamps,
            effective_chunk,
        )
    except AudioDecodeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        log.error("Transcription failed:\n%s", traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"Transcription failed: {exc}") from exc

    result["filename"] = file.filename
    return result


@app.post("/api/reload")
def reload_model():
    status = _snapshot_status()
    if status["state"] == "loading":
        raise HTTPException(status_code=409, detail="The model is already loading.")
    if status["state"] == "ready":
        return {"state": "ready", "message": "Model is already loaded."}
    global _pipe
    _pipe = None
    _start_loading()
    return {"state": "loading", "message": "Reloading the model."}


def _parse_bool(value: str | bool) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _transcribe_live_sync(audio: np.ndarray, language: str, task: str) -> dict[str, Any]:
    pipe = _ready_pipe()
    forced_language = None if language == "auto" else _language_code(language)
    generate_kwargs = build_generate_kwargs(forced_language, task, "none")
    with _infer_lock:
        _update_status(busy=True)
        try:
            import torch

            with torch.inference_mode():
                return pipe(audio, generate_kwargs=generate_kwargs)
        finally:
            _update_status(busy=False)


@app.websocket("/ws/transcribe")
async def transcribe_live(websocket: WebSocket) -> None:
    query = websocket.query_params
    try:
        language = (query.get("language") or "auto").strip().lower()
        if language != "auto" and _language_code(language) is None:
            raise ValueError(f"Unknown language {language!r}.")
        task = (query.get("task") or DEFAULT_TASK).strip().lower()
        if task not in TASKS:
            raise ValueError("task must be 'transcribe' or 'translate'.")
        sample_rate = int(query.get("sample_rate", 16000))
    except (TypeError, ValueError) as exc:
        await websocket.accept()
        await websocket.send_json({
            "type": "error",
            "code": "bad-request",
            "message": str(exc),
            "fatal": True,
        })
        await websocket.close(code=1008)
        return

    if not 8000 <= sample_rate <= 192000:
        await websocket.accept()
        await websocket.send_json({
            "type": "error",
            "code": "bad-sample-rate",
            "message": "sample_rate must be between 8000 and 192000.",
            "fatal": True,
        })
        await websocket.close(code=1008)
        return

    partials = _parse_bool(query.get("partials", "0"))
    status = _snapshot_status()
    if status["state"] != "ready" or _pipe is None:
        await websocket.accept()
        await websocket.send_json({
            "type": "error",
            "code": "model-not-ready",
            "state": status["state"],
            "message": status["error"] or status["message"] or "The model is not ready.",
            "fatal": True,
        })
        await websocket.close(code=1013)
        return

    session = LiveSession(
        websocket,
        _transcribe_live_sync,
        MODEL_ID,
        language,
        task,
        sample_rate,
        partials,
        PARTIAL_INTERVAL,
        VAD_THRESHOLD,
        LIVE_SILENCE_MS,
        LIVE_MAX_SEGMENT_S,
    )
    await session.run()
