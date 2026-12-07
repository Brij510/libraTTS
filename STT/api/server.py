"""Local FastAPI server for Libra STT.

Run it with ./api.sh or api.bat (or: python -m uvicorn api.server:app --port 8001).

The model is openai/whisper-small, loaded with Transformers' ASR pipeline.
Whisper is not a streaming model: it transcribes bounded windows (30 s) in one
pass.  The WebSocket endpoint below therefore implements an application-level
live loop: browser PCM -> energy VAD -> an in-progress utterance -> rolling
partial re-decodes -> one final transcript per utterance.  See README.md.

Endpoints
---------
GET  /api/health      model load state, device, dtype, busy flag
GET  /api/meta        model, languages, tasks, live protocol, limits
POST /api/transcribe  multipart upload -> JSON transcript (complete file)
POST /api/reload      retry loading after a failed load
WS   /ws/transcribe   live PCM in, JSON partial/final events out

Environment
-----------
STT_MODEL             HF repo id or local folder (default: openai/whisper-small)
STT_DEVICE            auto | cpu | cuda | cuda:0 | mps (default: auto)
STT_DTYPE             auto | float32 | float16 | bfloat16 (default: auto)
STT_PARTIAL_INTERVAL  seconds between partial decodes (default: 1.2)
STT_VAD_THRESHOLD     normalized RMS gate, 0..1 (default: 0.01)
STT_SILENCE_MS        trailing silence that ends an utterance (default: 700)
STT_MAX_SEGMENT_S     hard cap for one live utterance (default: 28)
STT_MAX_UPLOAD_MB     upload size limit (default: 50)
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import os
import threading
import time
import traceback
from collections import deque
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

log = logging.getLogger("libra.stt")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


# --------------------------------------------------------------------- config

def _env_int(name: str, default: int, low: int, high: int) -> int:
    raw = os.environ.get(name, "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        value = default
    return min(max(value, low), high)


def _env_float(name: str, default: float, low: float, high: float) -> float:
    raw = os.environ.get(name, "").strip()
    try:
        value = float(raw) if raw else default
    except ValueError:
        value = default
    return min(max(value, low), high)


MODEL = os.environ.get("STT_MODEL", "").strip() or "openai/whisper-small"
DEVICE = os.environ.get("STT_DEVICE", "").strip().lower() or "auto"
DTYPE = os.environ.get("STT_DTYPE", "").strip().lower() or "auto"
PARTIAL_INTERVAL = _env_float("STT_PARTIAL_INTERVAL", 1.2, 0.4, 10.0)
VAD_THRESHOLD = _env_float("STT_VAD_THRESHOLD", 0.01, 0.0005, 0.5)
SILENCE_MS = _env_int("STT_SILENCE_MS", 700, 300, 3000)
MAX_SEGMENT_S = _env_int("STT_MAX_SEGMENT_S", 28, 5, 28)
MAX_UPLOAD_MB = _env_int("STT_MAX_UPLOAD_MB", 50, 1, 500)
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024

TARGET_RATE = 16_000          # Whisper's feature extractor input rate
FRAME_MS = 20
FRAME_SAMPLES = TARGET_RATE * FRAME_MS // 1000   # 320 samples
PRE_ROLL_MS = 300
PRE_ROLL_FRAMES = PRE_ROLL_MS // FRAME_MS        # 15
MIN_SPEECH_MS = 250
HANGOVER_RATIO = 0.62         # hysteresis: keep a segment while RMS >= 62% of gate
PROTOCOL = "libra-stt-live/1"

# Whisper's 99 language codes, with display names for the UI.  The order is the
# model card / tokenizer order (Whisper small has no Cantonese/yue).
WHISPER_LANGUAGES: tuple[tuple[str, str], ...] = (
    ("en", "English"), ("zh", "Chinese"), ("de", "German"), ("es", "Spanish"),
    ("ru", "Russian"), ("ko", "Korean"), ("fr", "French"), ("ja", "Japanese"),
    ("pt", "Portuguese"), ("tr", "Turkish"), ("pl", "Polish"), ("ca", "Catalan"),
    ("nl", "Dutch"), ("ar", "Arabic"), ("sv", "Swedish"), ("it", "Italian"),
    ("id", "Indonesian"), ("hi", "Hindi"), ("fi", "Finnish"), ("vi", "Vietnamese"),
    ("he", "Hebrew"), ("uk", "Ukrainian"), ("el", "Greek"), ("ms", "Malay"),
    ("cs", "Czech"), ("ro", "Romanian"), ("da", "Danish"), ("hu", "Hungarian"),
    ("ta", "Tamil"), ("no", "Norwegian"), ("th", "Thai"), ("ur", "Urdu"),
    ("hr", "Croatian"), ("bg", "Bulgarian"), ("lt", "Lithuanian"), ("la", "Latin"),
    ("mi", "Maori"), ("ml", "Malayalam"), ("cy", "Welsh"), ("sk", "Slovak"),
    ("te", "Telugu"), ("fa", "Persian"), ("lv", "Latvian"), ("bn", "Bengali"),
    ("sr", "Serbian"), ("az", "Azerbaijani"), ("sl", "Slovenian"), ("kn", "Kannada"),
    ("et", "Estonian"), ("mk", "Macedonian"), ("br", "Breton"), ("eu", "Basque"),
    ("is", "Icelandic"), ("hy", "Armenian"), ("ne", "Nepali"), ("mn", "Mongolian"),
    ("bs", "Bosnian"), ("kk", "Kazakh"), ("sq", "Albanian"), ("sw", "Swahili"),
    ("gl", "Galician"), ("mr", "Marathi"), ("pa", "Punjabi"), ("si", "Sinhala"),
    ("km", "Khmer"), ("sn", "Shona"), ("yo", "Yoruba"), ("so", "Somali"),
    ("af", "Afrikaans"), ("oc", "Occitan"), ("ka", "Georgian"), ("be", "Belarusian"),
    ("tg", "Tajik"), ("sd", "Sindhi"), ("gu", "Gujarati"), ("am", "Amharic"),
    ("yi", "Yiddish"), ("lo", "Lao"), ("uz", "Uzbek"), ("fo", "Faroese"),
    ("ht", "Haitian Creole"), ("ps", "Pashto"), ("tk", "Turkmen"), ("nn", "Nynorsk"),
    ("mt", "Maltese"), ("sa", "Sanskrit"), ("lb", "Luxembourgish"), ("my", "Myanmar"),
    ("bo", "Tibetan"), ("tl", "Tagalog"), ("mg", "Malagasy"), ("as", "Assamese"),
    ("tt", "Tatar"), ("haw", "Hawaiian"), ("ln", "Lingala"), ("ha", "Hausa"),
    ("ba", "Bashkir"), ("jw", "Javanese"), ("su", "Sundanese"),
)
LANGUAGE_CODES = {code for code, _ in WHISPER_LANGUAGES}
LANGUAGE_NAMES = {name.lower(): code for code, name in WHISPER_LANGUAGES}
TASKS = (
    {"id": "transcribe", "name": "Transcribe", "description": "Write the speech in its own language."},
    {"id": "translate", "name": "Translate to English", "description": "Write any speech as English text."},
)
FALLBACK_PARAMETERS = 244_000_000  # model card: 244M parameters


# --------------------------------------------------------------------- status

_state_lock = threading.Lock()
_runtime: "ModelRuntime | None" = None

_status: dict[str, Any] = {
    "state": "starting",       # starting | loading | ready | error
    "message": "Waiting to load the model.",
    "error": None,
    "busy": False,
    "model": MODEL,
    "device": DEVICE,
    "dtype": DTYPE,
    "load_seconds": None,
    "loaded_at": None,
    "parameter_count": FALLBACK_PARAMETERS,
    "protocol": PROTOCOL,
}


def _update_status(**changes: Any) -> None:
    with _state_lock:
        _status.update(changes)


def _snapshot_status() -> dict[str, Any]:
    with _state_lock:
        return dict(_status)


def _get_runtime() -> "ModelRuntime | None":
    with _state_lock:
        if _status["state"] == "ready" and _runtime is not None:
            return _runtime
    return None


# ---------------------------------------------------------------------- model

def _resolve_device(torch: Any) -> str:
    requested = DEVICE
    if requested == "auto":
        if torch.cuda.is_available():
            return "cuda:0"
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            return "mps"
        return "cpu"
    if requested.startswith("cuda") and not torch.cuda.is_available():
        raise RuntimeError(
            f"STT_DEVICE={requested!r} but CUDA is not available in this PyTorch install. "
            "Use STT_DEVICE=cpu or install a CUDA build of torch."
        )
    if requested == "mps":
        available = getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()
        if not available:
            raise RuntimeError("STT_DEVICE=mps was requested but MPS is not available.")
    return requested


def _resolve_dtype(torch: Any, device: str) -> Any:
    requested = DTYPE
    cuda = device.startswith("cuda")
    if requested == "auto":
        return torch.float16 if cuda else torch.float32
    mapping = {
        "float32": torch.float32,
        "float16": torch.float16,
        "bfloat16": torch.bfloat16,
        "fp32": torch.float32,
        "fp16": torch.float16,
        "bf16": torch.bfloat16,
    }
    if requested not in mapping:
        raise RuntimeError(
            f"Unknown STT_DTYPE={requested!r}; expected auto, float32, float16 or bfloat16."
        )
    dtype = mapping[requested]
    # CPU half precision is both slow and badly supported for Whisper.
    if not cuda and dtype != torch.float32:
        log.warning("STT_DTYPE=%s is not supported on %s; using float32.", requested, device)
        return torch.float32
    return dtype


class ModelRuntime:
    """The loaded pipeline plus the lock that serializes model access."""

    def __init__(self, pipe: Any, device: str, dtype: str, parameters: int) -> None:
        self.pipe = pipe
        self.device = device
        self.dtype = dtype
        self.parameters = parameters
        self.lock = threading.Lock()

    def transcribe(
        self,
        audio: np.ndarray,
        language: str = "auto",
        task: str = "transcribe",
        timestamps: bool | str = False,
    ) -> dict[str, Any]:
        """One complete decode.  Safe to call from a worker thread."""
        if audio.size == 0:
            return {"text": ""}
        generate_kwargs: dict[str, Any] = {"task": task}
        if language and language != "auto":
            # Whisper's generation mixin accepts ISO codes (and language names).
            generate_kwargs["language"] = language
        return_timestamps = "word" if timestamps == "word" else bool(timestamps)
        with self.lock:
            _update_status(busy=True)
            try:
                import torch

                with torch.inference_mode():
                    return self.pipe(
                        audio.astype(np.float32, copy=False),
                        return_timestamps=return_timestamps,
                        generate_kwargs=generate_kwargs,
                        # The pipeline is created with chunk_length_s=30, so even
                        # uploads longer than Whisper's window are chunked safely.
                    )
            finally:
                _update_status(busy=False)


def _load_model() -> None:
    """Download (first run) and load the model in a background thread."""
    global _runtime
    with _state_lock:
        if _status["state"] in ("loading", "ready"):
            return
        _status.update(
            state="loading",
            message="Downloading and loading openai/whisper-small. The first run can take a while.",
            error=None,
            load_seconds=None,
            loaded_at=None,
            busy=False,
        )
    log.info("Loading %s (device=%s, dtype=%s)", MODEL, DEVICE, DTYPE)
    t0 = time.perf_counter()
    try:
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

        device = _resolve_device(torch)
        dtype = _resolve_dtype(torch, device)
        model = AutoModelForSpeechSeq2Seq.from_pretrained(
            MODEL,
            torch_dtype=dtype,
            low_cpu_mem_usage=True,
            use_safetensors=True,
        )
        model.to(device)
        processor = AutoProcessor.from_pretrained(MODEL)
        pipe = pipeline(
            "automatic-speech-recognition",
            model=model,
            tokenizer=processor.tokenizer,
            feature_extractor=processor.feature_extractor,
            device=device,
            chunk_length_s=30,
        )
        parameters = int(sum(p.numel() for p in model.parameters()))
        elapsed = round(time.perf_counter() - t0, 2)
        runtime = ModelRuntime(pipe, device, str(dtype).replace("torch.", ""), parameters)
        with _state_lock:
            _runtime = runtime
            _status.update(
                state="ready",
                message="Model ready.",
                error=None,
                device=device,
                dtype=runtime.dtype,
                parameter_count=parameters,
                load_seconds=elapsed,
                loaded_at=datetime.now().isoformat(timespec="seconds"),
                busy=False,
            )
        log.info(
            "Model ready in %.1fs: %d parameters on %s (%s)",
            elapsed, parameters, device, runtime.dtype,
        )
    except Exception as exc:  # noqa: BLE001 - surfaced to the client
        log.error("Model load failed:\n%s", traceback.format_exc())
        with _state_lock:
            _runtime = None
            _status.update(
                state="error",
                message="The model could not be loaded.",
                error=f"{type(exc).__name__}: {exc}",
                busy=False,
            )


def _start_loading() -> None:
    threading.Thread(target=_load_model, name="libra-stt-load", daemon=True).start()


@asynccontextmanager
async def lifespan(_: FastAPI):
    _start_loading()
    yield


app = FastAPI(
    title="Libra STT local API",
    description=(
        "Local speech-to-text with openai/whisper-small. Complete-file uploads "
        "and an application-level live WebSocket loop."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# --------------------------------------------------------------- audio helpers

def _resample_to_16k(audio: np.ndarray, source_rate: int) -> np.ndarray:
    audio = np.nan_to_num(np.asarray(audio, dtype=np.float32), copy=False)
    if source_rate == TARGET_RATE:
        return audio
    if source_rate <= 0:
        raise ValueError("Invalid audio sample rate.")
    from math import gcd

    from scipy.signal import resample_poly

    divisor = gcd(int(source_rate), TARGET_RATE)
    up = TARGET_RATE // divisor
    down = int(source_rate) // divisor
    return np.asarray(resample_poly(audio, up, down), dtype=np.float32)


def _decode_with_pyav(data: bytes) -> tuple[np.ndarray, int]:
    """Decode any container PyAV supports (MP3, OGG, M4A, WebM, ...) to mono."""
    import av

    container = av.open(io.BytesIO(data))
    try:
        if not container.streams.audio:
            raise ValueError("The file has no audio stream.")
        stream = container.streams.audio[0]
        rate = int(stream.rate or TARGET_RATE)
        resampler = av.AudioResampler(format="flt", layout="mono")
        pieces: list[np.ndarray] = []

        def collect(frames: Any) -> None:
            for frame in frames or ():
                array = np.asarray(frame.to_ndarray(), dtype=np.float32)
                pieces.append(array.reshape(-1))
                if getattr(frame, "sample_rate", None):
                    nonlocal rate
                    rate = int(frame.sample_rate)

        for frame in container.decode(stream):
            collect(resampler.resample(frame))
        try:
            collect(resampler.resample(None))
        except Exception:  # noqa: BLE001 - older PyAV builds cannot flush this way
            pass
        if not pieces:
            raise ValueError("The file contains no decodable audio.")
        return np.concatenate(pieces).astype(np.float32), rate
    finally:
        container.close()


def decode_audio(data: bytes) -> tuple[np.ndarray, int]:
    """Decode WAV/FLAC/OGG/MP3 (and more) to mono float32 at 16 kHz.

    SoundFile/librosa-style decoding via libsndfile handles the common formats
    without a system ffmpeg.  PyAV is the fallback for everything else and also
    bundles its own FFmpeg libraries, so no external ffmpeg binary is needed.
    """
    if not data:
        raise ValueError("The uploaded file is empty.")
    try:
        import soundfile as sf

        with sf.SoundFile(io.BytesIO(data)) as handle:
            source_rate = int(handle.samplerate)
            frames = handle.read(dtype="float32", always_2d=True)
        if frames.size == 0:
            raise ValueError("The file contains no audio samples.")
        mono = frames.mean(axis=1).astype(np.float32)
    except Exception as soundfile_error:  # noqa: BLE001 - try the broader decoder
        try:
            mono, source_rate = _decode_with_pyav(data)
        except Exception as av_error:  # noqa: BLE001 - report a useful message
            raise ValueError(
                "Could not decode this audio file. Try WAV, FLAC, OGG or MP3. "
                f"(soundfile: {soundfile_error}; av: {av_error})"
            ) from av_error
    if mono.size == 0:
        raise ValueError("The file contains no audio samples.")
    return _resample_to_16k(mono, source_rate), source_rate


# --------------------------------------------------------------- live helpers

class StreamingResampler:
    """Continuous linear resampler for arbitrary WebSocket audio chunks.

    Browsers usually ignore a requested 16 kHz AudioContext and deliver 44.1 or
    48 kHz instead.  Resampling each network chunk independently would create a
    click at every boundary, so this keeps the last source sample and the
    fractional read position between calls.  Linear interpolation is plenty for
    speech and keeps the live path dependency-free.
    """

    def __init__(self, source_rate: int, target_rate: int = TARGET_RATE) -> None:
        self.source_rate = int(source_rate)
        self.target_rate = int(target_rate)
        self.passthrough = self.source_rate == self.target_rate
        self.step = self.source_rate / self.target_rate
        self.buffer = np.zeros(0, dtype=np.float32)
        self.position = 0.0

    def process(self, samples: np.ndarray) -> np.ndarray:
        if self.passthrough:
            return samples.astype(np.float32, copy=False)
        self.buffer = np.concatenate((self.buffer, np.asarray(samples, dtype=np.float32)))
        if self.buffer.size < 2:
            return np.zeros(0, dtype=np.float32)
        count = int(math.floor((self.buffer.size - 1 - self.position) / self.step)) + 1
        if count <= 0:
            return np.zeros(0, dtype=np.float32)
        positions = self.position + np.arange(count, dtype=np.float64) * self.step
        output = np.interp(
            positions,
            np.arange(self.buffer.size, dtype=np.float64),
            self.buffer,
        ).astype(np.float32)
        next_position = self.position + count * self.step
        consumed = int(math.floor(next_position))
        if consumed > 0:
            self.buffer = self.buffer[consumed:]
            next_position -= consumed
        self.position = next_position
        return output


def _clean_text(result: dict[str, Any] | None) -> str:
    if not result:
        return ""
    return str(result.get("text") or "").strip()


def _normalize_language(value: str) -> str:
    value = (value or "auto").strip().lower()
    if value in ("", "auto"):
        return "auto"
    if value in LANGUAGE_CODES:
        return value
    if value in LANGUAGE_NAMES:
        return LANGUAGE_NAMES[value]
    raise ValueError(f"Unknown language {value!r}; use 'auto' or one of the Whisper ISO codes.")


def _normalize_task(value: str) -> str:
    value = (value or "transcribe").strip().lower()
    if value not in ("transcribe", "translate"):
        raise ValueError("task must be 'transcribe' or 'translate'.")
    return value


def _event_status(state: str, message: str, segment: int | None = None) -> dict[str, Any]:
    event: dict[str, Any] = {"type": "status", "state": state, "message": message}
    if segment is not None:
        event["segment"] = segment
    return event


@dataclass
class InferenceJob:
    kind: str                  # "partial" | "final"
    segment: int
    audio: np.ndarray
    token: object
    start: float
    end: float
    duration: float
    voiced_ms: int
    future: asyncio.Future | None = None


class LiveSession:
    """One WebSocket connection: PCM in, VAD, partial/final events out.

    The VAD and the inference worker run as separate coroutines.  A final decode
    therefore never blocks audio intake: the next utterance can start while the
    previous one is still being transcribed.  Model access itself is serialized
    by ModelRuntime.lock.
    """

    def __init__(
        self,
        websocket: WebSocket,
        runtime: ModelRuntime,
        language: str,
        task: str,
        sample_rate: int,
        partials: bool,
    ) -> None:
        self.ws = websocket
        self.runtime = runtime
        self.language = language
        self.task = task
        self.client_rate = sample_rate
        self.partials_enabled = partials

        self.audio_q: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=256)
        self.infer_q: asyncio.Queue[InferenceJob | None] = asyncio.Queue()
        self.out_q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        self.resampler = StreamingResampler(sample_rate)
        self.byte_remainder = b""
        self.frame_buffer = np.zeros(0, dtype=np.float32)
        self.total_samples = 0

        # Utterance state.  Frames are 20 ms of 16 kHz audio.
        self.preroll: deque[np.ndarray] = deque(maxlen=PRE_ROLL_FRAMES)
        self.segment_frames: list[np.ndarray] = []
        self.segment_started = False
        self.segment_id = 0
        self.next_segment_id = 1
        self.segment_start_sample = 0
        self.segment_voiced_ms = 0
        self.silence_ms = 0

        # Partial bookkeeping.  The token changes at every utterance boundary so
        # an in-flight partial for an old segment can be discarded cheaply.
        self.segment_token: object = object()
        self.partial_inflight = False
        self.last_partial_at = 0.0
        self.last_partial_text = ""

        self.pending_finals: set[asyncio.Future] = set()
        self.last_error_text = ""
        self.last_error_at = 0.0
        self.stopping = False
        self.stopped = False

    # ------------------------------------------------------------- outbound

    async def emit(self, event: dict[str, Any]) -> None:
        await self.out_q.put(event)

    async def emit_status(self, state: str, message: str, segment: int | None = None) -> None:
        await self.emit(_event_status(state, message, segment))

    async def _sender(self) -> None:
        while True:
            event = await self.out_q.get()
            if event is None:
                return
            try:
                await self.ws.send_json(event)
            except Exception:  # noqa: BLE001 - client is gone
                return

    async def _report_error(self, code: str, message: str, fatal: bool = False) -> None:
        now = time.monotonic()
        if message == self.last_error_text and now - self.last_error_at < 5.0:
            return
        self.last_error_text = message
        self.last_error_at = now
        await self.emit({"type": "error", "code": code, "message": message, "fatal": fatal})

    # -------------------------------------------------------------- inbound

    async def _receiver(self) -> None:
        try:
            while True:
                message = await self.ws.receive()
                kind = message.get("type")
                if kind == "websocket.disconnect":
                    break
                data = message.get("bytes")
                if data:
                    await self.audio_q.put(data)
                    continue
                text = message.get("text")
                if not text:
                    continue
                try:
                    payload = json.loads(text)
                except (TypeError, ValueError):
                    continue
                if payload.get("type") == "stop":
                    break
        except Exception:  # noqa: BLE001 - disconnect races are normal
            pass
        finally:
            # Sentinel tells the processor to flush the last utterance.
            with suppress(Exception):
                self.audio_q.put_nowait(None)

    # ------------------------------------------------------------ inference

    async def _inference_worker(self) -> None:
        while True:
            job = await self.infer_q.get()
            if job is None:
                return
            try:
                if job.kind == "partial":
                    if job.token is not self.segment_token or not self.segment_started:
                        continue
                    t0 = time.monotonic()
                    result = await asyncio.to_thread(
                        self.runtime.transcribe, job.audio, self.language, self.task, False
                    )
                    elapsed = time.monotonic() - t0
                    if job.token is not self.segment_token or not self.segment_started:
                        continue
                    text = _clean_text(result)
                    if not text or text == self.last_partial_text:
                        continue
                    self.last_partial_text = text
                    await self.emit({
                        "type": "partial",
                        "segment": job.segment,
                        "text": text,
                        "speech_seconds": round(job.duration, 2),
                        "start": round(job.start, 2),
                        "end": round(job.end, 2),
                        "processing_seconds": round(elapsed, 2),
                    })
                    continue

                # Final decode: exactly one final event per utterance.
                t0 = time.monotonic()
                result = await asyncio.to_thread(
                    self.runtime.transcribe, job.audio, self.language, self.task, False
                )
                elapsed = time.monotonic() - t0
                text = _clean_text(result)
                event: dict[str, Any] = {
                    "type": "final",
                    "segment": job.segment,
                    "text": text,
                    "duration": round(job.duration, 2),
                    "speech_seconds": round(job.voiced_ms / 1000.0, 2),
                    "start": round(job.start, 2),
                    "end": round(job.end, 2),
                    "processing_seconds": round(elapsed, 2),
                }
                if not text:
                    event["discarded"] = True
                await self.emit(event)
                if not self.segment_started and not self.stopping:
                    await self.emit_status("listening", "Listening for speech.", None)
            except Exception as exc:  # noqa: BLE001 - keep the session alive
                log.error("Live inference failed:\n%s", traceback.format_exc())
                await self._report_error("inference-error", f"Inference failed: {exc}")
            finally:
                if job.kind == "partial":
                    self.partial_inflight = False
                if job.future is not None and not job.future.done():
                    job.future.set_result(None)

    # --------------------------------------------------------------- segment

    async def _begin_segment(self, current_frame: np.ndarray) -> None:
        self.segment_started = True
        self.segment_id = self.next_segment_id
        self.next_segment_id += 1
        self.segment_token = object()
        self.segment_frames = list(self.preroll)
        if not self.segment_frames or self.segment_frames[-1] is not current_frame:
            self.segment_frames.append(current_frame)
        frames_total = sum(frame.size for frame in self.segment_frames)
        self.segment_start_sample = max(0, self.total_samples - frames_total)
        self.segment_voiced_ms = FRAME_MS
        self.silence_ms = 0
        self.last_partial_at = 0.0
        self.last_partial_text = ""
        await self.emit_status("speech", "Speech detected.", self.segment_id)

    def _segment_audio(self) -> np.ndarray:
        if not self.segment_frames:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(self.segment_frames).astype(np.float32, copy=False)

    def _segment_times(self) -> tuple[float, float]:
        start = self.segment_start_sample / TARGET_RATE
        end = self.total_samples / TARGET_RATE
        return max(0.0, start), max(start, end)

    async def _maybe_partial(self) -> None:
        if not self.partials_enabled or not self.segment_started or self.partial_inflight:
            return
        audio = self._segment_audio()
        duration = audio.size / TARGET_RATE
        if duration < 0.6:
            return
        now = time.monotonic()
        if now - self.last_partial_at < PARTIAL_INTERVAL:
            return
        self.partial_inflight = True
        self.last_partial_at = now
        start, end = self._segment_times()
        self.infer_q.put_nowait(InferenceJob(
            kind="partial",
            segment=self.segment_id,
            audio=audio.copy(),
            token=self.segment_token,
            start=start,
            end=end,
            duration=duration,
            voiced_ms=self.segment_voiced_ms,
        ))

    async def _finish_segment(self, reason: str = "silence") -> None:
        if not self.segment_started:
            return
        audio = self._segment_audio()
        voiced_ms = self.segment_voiced_ms
        duration = audio.size / TARGET_RATE
        start, end = self._segment_times()
        segment = self.segment_id

        # Reset utterance state immediately so the next speech onset is tracked
        # while the final inference runs in the background.
        self.segment_started = False
        self.segment_frames = []
        self.segment_voiced_ms = 0
        self.silence_ms = 0
        self.segment_token = object()

        # Keep only the silent tail as pre-roll for the next utterance.  This
        # preserves word onsets after a pause without feeding old speech back in.
        tail_frames = min(PRE_ROLL_FRAMES, SILENCE_MS // FRAME_MS)
        if reason == "silence":
            self.preroll = deque(list(self.preroll)[-tail_frames:], maxlen=PRE_ROLL_FRAMES)
        elif reason == "max":
            self.preroll.clear()

        if voiced_ms < MIN_SPEECH_MS or duration <= 0:
            if not self.segment_started and not self.stopping:
                await self.emit_status("listening", "Listening for speech.", None)
            return

        await self.emit_status("processing", "Transcribing speech...", segment)
        future = asyncio.get_running_loop().create_future()
        self.pending_finals.add(future)
        future.add_done_callback(self.pending_finals.discard)
        self.infer_q.put_nowait(InferenceJob(
            kind="final",
            segment=segment,
            audio=audio,
            token=object(),
            start=start,
            end=end,
            duration=duration,
            voiced_ms=voiced_ms,
            future=future,
        ))

    async def _handle_frame(self, frame: np.ndarray) -> None:
        rms = float(np.sqrt(np.mean(np.square(frame, dtype=np.float64))))
        gate = VAD_THRESHOLD * (HANGOVER_RATIO if self.segment_started else 1.0)
        voiced = rms >= gate
        self.preroll.append(frame)

        if not self.segment_started:
            if not voiced:
                return
            await self._begin_segment(frame)
            return

        self.segment_frames.append(frame)
        if voiced:
            self.segment_voiced_ms += FRAME_MS
            self.silence_ms = 0
        else:
            self.silence_ms += FRAME_MS

        if self.silence_ms >= SILENCE_MS:
            await self._finish_segment("silence")
            return
        if len(self.segment_frames) * FRAME_MS >= MAX_SEGMENT_S * 1000:
            await self._finish_segment("max")
            return
        await self._maybe_partial()

    async def _feed(self, pcm: bytes) -> None:
        pcm = self.byte_remainder + pcm
        usable = len(pcm) - (len(pcm) % 2)
        self.byte_remainder = pcm[usable:]
        pcm = pcm[:usable]
        if not pcm:
            return
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        resampled = self.resampler.process(samples)
        if resampled.size == 0:
            return
        self.total_samples += int(resampled.size)
        self.frame_buffer = np.concatenate((self.frame_buffer, resampled))
        while self.frame_buffer.size >= FRAME_SAMPLES:
            frame = self.frame_buffer[:FRAME_SAMPLES].copy()
            self.frame_buffer = self.frame_buffer[FRAME_SAMPLES:]
            await self._handle_frame(frame)

    # ----------------------------------------------------------------- run

    async def _processor(self) -> None:
        try:
            while True:
                item = await self.audio_q.get()
                if item is None:
                    break
                await self._feed(item)
        finally:
            await self._flush_and_stop()

    async def _flush_and_stop(self) -> None:
        if self.stopped:
            return
        self.stopped = True
        self.stopping = True
        if self.segment_started:
            await self._finish_segment("stop")
        if self.pending_finals:
            # Wait for every queued final decode so the client receives the last
            # utterance before the socket closes.  A slow CPU can take a while.
            try:
                await asyncio.wait_for(
                    asyncio.gather(*list(self.pending_finals), return_exceptions=True),
                    timeout=300.0,
                )
            except asyncio.TimeoutError:
                await self._report_error("final-timeout", "The final decode did not finish in time.")
        await self.emit_status("stopped", "Stopped.", None)

    async def run(self) -> None:
        await self.ws.accept()
        await self.emit({
            "type": "ready",
            "protocol": PROTOCOL,
            "model": MODEL,
            "sample_rate": TARGET_RATE,
            "client_sample_rate": self.client_rate,
            "language": self.language,
            "task": self.task,
            "partials": self.partials_enabled,
            "partial_interval_s": PARTIAL_INTERVAL,
            "vad_threshold": VAD_THRESHOLD,
            "frame_ms": FRAME_MS,
            "pre_roll_ms": PRE_ROLL_MS,
            "min_speech_ms": MIN_SPEECH_MS,
            "silence_ms": SILENCE_MS,
            "max_segment_s": MAX_SEGMENT_S,
        })

        sender = asyncio.create_task(self._sender(), name="stt-ws-sender")
        worker = asyncio.create_task(self._inference_worker(), name="stt-infer")
        receiver = asyncio.create_task(self._receiver(), name="stt-ws-receiver")
        try:
            await self._processor()
        except Exception as exc:  # noqa: BLE001 - one session must not kill the app
            log.error("Live session failed:\n%s", traceback.format_exc())
            await self._report_error("session-error", f"Live session failed: {exc}", fatal=True)
        finally:
            receiver.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await receiver
            self.infer_q.put_nowait(None)
            with suppress(asyncio.CancelledError, Exception):
                await worker
            self.out_q.put_nowait(None)
            with suppress(asyncio.CancelledError, Exception):
                await sender
            with suppress(Exception):
                await self.ws.close()
            log.info(
                "Live session closed (client_rate=%d, language=%s, task=%s)",
                self.client_rate, self.language, self.task,
            )


# -------------------------------------------------------------------- routes

@app.get("/", include_in_schema=False)
def index():
    return RedirectResponse("/docs")


@app.get("/api/health")
def health():
    return _snapshot_status()


@app.get("/api/meta")
def meta():
    status = _snapshot_status()
    loaded = status["state"] == "ready"
    parameters = status.get("parameter_count") or FALLBACK_PARAMETERS
    timestamp_modes = ["none", "sentence"]
    if _runtime is not None and getattr(_runtime.pipe.model.config, "alignment_heads", None):
        timestamp_modes.append("word")
    return {
        "model": MODEL,
        "model_card": "https://huggingface.co/openai/whisper-small",
        "license": "Apache-2.0",
        "architecture": "Whisper encoder-decoder transformer (244M parameters)",
        "parameter_count": parameters,
        "parameter_count_label": "244M",
        "languages": [
            {"code": code, "name": name}
            for code, name in sorted(WHISPER_LANGUAGES, key=lambda item: item[1])
        ],
        "language_count": len(WHISPER_LANGUAGES),
        "auto_language": True,
        "tasks": list(TASKS),
        "timestamp_modes": timestamp_modes,
        "sample_rates": {
            "model": TARGET_RATE,
            "websocket_default": TARGET_RATE,
            "websocket_accepted": "8000-192000 (resampled to 16000 server-side)",
            "uploads": "any rate; decoded and resampled to 16000",
        },
        "live": {
            "protocol": PROTOCOL,
            "transport": "WebSocket binary frames, 16-bit signed little-endian mono PCM",
            "frame_ms": FRAME_MS,
            "pre_roll_ms": PRE_ROLL_MS,
            "min_speech_ms": MIN_SPEECH_MS,
            "silence_ms": SILENCE_MS,
            "max_segment_s": MAX_SEGMENT_S,
            "partial_interval_s": PARTIAL_INTERVAL,
            "vad": "energy/RMS with hysteresis",
            "vad_threshold": VAD_THRESHOLD,
            "events": ["ready", "partial", "final", "status", "error"],
            "stop_message": {"type": "stop"},
            "note": "Whisper is not natively streaming; partials re-decode the current utterance.",
        },
        "endpoints": {
            "health": "/api/health",
            "meta": "/api/meta",
            "transcribe": "/api/transcribe",
            "reload": "/api/reload",
            "live": "/ws/transcribe",
            "docs": "/docs",
        },
        "limits": {
            "max_upload_mb": MAX_UPLOAD_MB,
            "max_segment_s": MAX_SEGMENT_S,
            "partial_interval_s": PARTIAL_INTERVAL,
        },
        "loaded": loaded,
    }


def _parse_bool(value: str | bool) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _parse_timestamp_mode(value: str | bool) -> bool | str:
    if isinstance(value, bool):
        return value
    token = str(value).strip().lower()
    if token in ("", "none", "false", "0", "no", "off"):
        return False
    if token in ("sentence", "true", "1", "yes", "on"):
        return True
    if token == "word":
        return "word"
    raise ValueError("timestamps must be false/none, true/sentence, or word.")


def _timestamps_payload(result: dict[str, Any]) -> list[dict[str, Any]] | None:
    chunks = result.get("chunks")
    if not chunks:
        return None
    parsed: list[dict[str, Any]] = []
    for chunk in chunks:
        stamp = chunk.get("timestamp")
        start: float | None = None
        end: float | None = None
        if isinstance(stamp, (list, tuple)):
            if len(stamp) > 0 and stamp[0] is not None:
                start = round(float(stamp[0]), 3)
            if len(stamp) > 1 and stamp[1] is not None:
                end = round(float(stamp[1]), 3)
        elif isinstance(stamp, (int, float)):
            start = round(float(stamp), 3)
        parsed.append({
            "start": start,
            "end": end,
            "text": str(chunk.get("text") or "").strip(),
        })
    return parsed


@app.post("/api/transcribe")
async def transcribe_upload(
    file: UploadFile = File(..., description="WAV, FLAC, OGG, MP3 or another PyAV-supported file"),
    language: str = Form("auto"),
    task: str = Form("transcribe"),
    timestamps: str = Form("false"),
):
    runtime = _get_runtime()
    if runtime is None:
        status = _snapshot_status()
        detail = status["error"] if status["state"] == "error" else status["message"]
        raise HTTPException(status_code=503, detail=detail or "Model is not ready.")
    try:
        language = _normalize_language(language)
        task = _normalize_task(task)
        timestamp_mode = _parse_timestamp_mode(timestamps)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if timestamp_mode == "word" and not getattr(runtime.pipe.model.config, "alignment_heads", None):
        raise HTTPException(
            status_code=400,
            detail="This Whisper checkpoint does not include alignment heads for word timestamps.",
        )

    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"The upload is larger than the {MAX_UPLOAD_MB} MB limit (STT_MAX_UPLOAD_MB).",
        )
    try:
        audio, source_rate = await asyncio.to_thread(decode_audio, data)
    except ValueError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc

    duration = audio.size / TARGET_RATE
    if duration < 0.05:
        raise HTTPException(status_code=400, detail="The audio is too short to transcribe.")
    t0 = time.perf_counter()
    try:
        result = await asyncio.to_thread(
            runtime.transcribe,
            audio,
            language,
            task,
            timestamp_mode,
        )
    except Exception as exc:  # noqa: BLE001
        log.error("Upload transcription failed:\n%s", traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"Transcription failed: {exc}") from exc
    elapsed = time.perf_counter() - t0
    payload = {
        "text": _clean_text(result),
        "language": language,
        "task": task,
        "duration": round(duration, 2),
        "source_sample_rate": source_rate,
        "processing_seconds": round(elapsed, 2),
        "model": MODEL,
        "device": runtime.device,
        "dtype": runtime.dtype,
        "timestamps": _timestamps_payload(result) if timestamp_mode else None,
    }
    log.info(
        "Transcribed %.1fs upload in %.1fs (language=%s, task=%s)",
        duration, elapsed, language, task,
    )
    return JSONResponse(payload)


@app.post("/api/reload")
def reload_model():
    status = _snapshot_status()
    if status["state"] == "loading":
        raise HTTPException(status_code=409, detail="The model is already loading.")
    if status["state"] == "ready":
        return {"state": "ready", "message": "Model is already loaded."}
    global _runtime
    with _state_lock:
        _runtime = None
    _start_loading()
    return {"state": "loading", "message": "Reloading the model."}


@app.websocket("/ws/transcribe")
async def transcribe_live(websocket: WebSocket) -> None:
    query = websocket.query_params
    try:
        language = _normalize_language(query.get("language", "auto"))
        task = _normalize_task(query.get("task", "transcribe"))
        sample_rate = int(query.get("sample_rate", TARGET_RATE))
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
    partials = _parse_bool(query.get("partials", "1"))

    runtime = _get_runtime()
    if runtime is None:
        status = _snapshot_status()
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

    session = LiveSession(websocket, runtime, language, task, sample_rate, partials)
    await session.run()
