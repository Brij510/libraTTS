"""Application-level live transcription helpers for the accurate STT API.

Whisper is not a streaming model.  The browser sends bounded microphone PCM,
an energy gate segments phrases, and each phrase is decoded by Whisper.  This
module is deliberately independent of the upload endpoint: the caller supplies
a synchronous ``transcribe(audio, language, task)`` function and the model name
used in the WebSocket handshake.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
import traceback
from collections import deque
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np
from fastapi import WebSocket

log = logging.getLogger("stt.live")

TARGET_RATE = 16_000
FRAME_MS = 20
FRAME_SAMPLES = TARGET_RATE * FRAME_MS // 1000
PRE_ROLL_MS = 300
PRE_ROLL_FRAMES = PRE_ROLL_MS // FRAME_MS
MIN_SPEECH_MS = 250
HANGOVER_RATIO = 0.62


def clean_text(result: dict[str, Any] | None) -> str:
    if not result:
        return ""
    return str(result.get("text") or "").strip()


def event_status(state: str, message: str, segment: int | None = None) -> dict[str, Any]:
    event: dict[str, Any] = {"type": "status", "state": state, "message": message}
    if segment is not None:
        event["segment"] = segment
    return event


class StreamingResampler:
    """Continuous linear resampler for arbitrary WebSocket audio chunks."""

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

    ``transcribe`` is a synchronous function called through a worker thread.
    Model-level serialization is the caller's responsibility.
    """

    def __init__(
        self,
        websocket: WebSocket,
        transcribe: Callable[[np.ndarray, str, str], dict[str, Any]],
        model: str,
        language: str,
        task: str,
        sample_rate: int,
        partials: bool,
        partial_interval: float,
        vad_threshold: float,
        silence_ms: int,
        max_segment_s: int,
    ) -> None:
        self.ws = websocket
        self.transcribe = transcribe
        self.model = model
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

        self.preroll: deque[np.ndarray] = deque(maxlen=PRE_ROLL_FRAMES)
        self.segment_frames: list[np.ndarray] = []
        self.segment_started = False
        self.segment_id = 0
        self.next_segment_id = 1
        self.segment_start_sample = 0
        self.segment_voiced_ms = 0
        self.silence_ms = 0

        self.segment_token: object = object()
        self.partial_inflight = False
        self.last_partial_at = 0.0
        self.last_partial_text = ""
        self.partial_interval_s = float(partial_interval)
        self.vad_threshold = float(vad_threshold)
        self.silence_target_ms = int(silence_ms)
        self.max_segment_s = int(max_segment_s)

        self.pending_finals: set[asyncio.Future] = set()
        self.last_error_text = ""
        self.last_error_at = 0.0
        self.stopping = False
        self.stopped = False

    # ------------------------------------------------------------- outbound

    async def emit(self, event: dict[str, Any]) -> None:
        await self.out_q.put(event)

    async def emit_status(self, state: str, message: str, segment: int | None = None) -> None:
        await self.emit(event_status(state, message, segment))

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
                        self.transcribe, job.audio, self.language, self.task
                    )
                    elapsed = time.monotonic() - t0
                    if job.token is not self.segment_token or not self.segment_started:
                        continue
                    text = clean_text(result)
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

                t0 = time.monotonic()
                result = await asyncio.to_thread(
                    self.transcribe, job.audio, self.language, self.task
                )
                elapsed = time.monotonic() - t0
                text = clean_text(result)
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
        if now - self.last_partial_at < self.partial_interval_s:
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

        self.segment_started = False
        self.segment_frames = []
        self.segment_voiced_ms = 0
        self.silence_ms = 0
        self.segment_token = object()

        tail_frames = min(PRE_ROLL_FRAMES, self.silence_target_ms // FRAME_MS)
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
        gate = self.vad_threshold * (HANGOVER_RATIO if self.segment_started else 1.0)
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

        if self.silence_ms >= self.silence_target_ms:
            await self._finish_segment("silence")
            return
        if len(self.segment_frames) * FRAME_MS >= self.max_segment_s * 1000:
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
            "model": self.model,
            "sample_rate": TARGET_RATE,
            "client_sample_rate": self.client_rate,
            "language": self.language,
            "task": self.task,
            "partials": self.partials_enabled,
            "partial_interval_s": self.partial_interval_s,
            "vad_threshold": self.vad_threshold,
            "frame_ms": FRAME_MS,
            "pre_roll_ms": PRE_ROLL_MS,
            "min_speech_ms": MIN_SPEECH_MS,
            "silence_ms": self.silence_target_ms,
            "max_segment_s": self.max_segment_s,
        })

        sender = asyncio.create_task(self._sender(), name="stt-slow-ws-sender")
        worker = asyncio.create_task(self._inference_worker(), name="stt-slow-infer")
        receiver = asyncio.create_task(self._receiver(), name="stt-slow-ws-receiver")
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
