# Whisper STT — live local console

A small front end and HTTP API around
[`openai/whisper-small`](https://huggingface.co/openai/whisper-small), running
privately on your machine with PyTorch and Transformers.

- **Live API** — FastAPI on `http://127.0.0.1:8001`, started with `./api.sh`
- **Live UI** — microphone console on `http://127.0.0.1:8081`, started with `./web.sh`
- **File UI** — fast file transcription at `/file.html` using the same model and API
- **WebSocket** — `WS /ws/transcribe` accepts 16-bit PCM and emits partial/final events
- **Complete files** — `POST /api/transcribe` accepts WAV, FLAC, OGG, MP3, M4A and more
- No build step, no accounts, and audio never leaves the machine after setup.

> **Model:** this repository contains only the local API and UI. Whisper small
> is downloaded from Hugging Face on first run. It is a 244M-parameter
> multilingual encoder-decoder model licensed Apache-2.0. Its LibriSpeech
> clean WER is about 3.43%.

```text
STT/
├── run.py             # cross-platform launcher: api | web | test
├── setup.sh / .bat    # venv + packages + optional model + test
├── api.sh / api.bat   # start the API
├── web.sh / web.bat   # start the web UI
├── api/server.py      # FastAPI app, Whisper pipeline and live session
├── web/               # build-free microphone console plus file mode
└── test/              # sample file and API smoke test
```

## Requirements

- Python 3.11–3.14 (3.13 or 3.14 recommended; current PyTorch wheels target 3.11+)
- About 2 GB of disk for PyTorch plus the model
- Microphone permission for live mode
- Any CPU; CUDA or Apple MPS is much faster when available

## Setup

| Platform | Command |
| --- | --- |
| Linux / macOS | `./setup.sh` |
| Windows | `setup.bat` |

The setup script creates a fresh `venv/`, installs the model and API
dependencies, downloads Whisper small, then transcribes `test/sample.wav`
through the API. A successful setup therefore proves the model, decoder and
HTTP endpoint work.

Useful flags:

```bash
./setup.sh --skip-model --skip-tests
```

```bat
setup.bat --python "C:\Path\To\Python\python.exe" --skip-model --skip-tests
```

To install by hand:

```bash
python3.13 -m venv venv
venv/bin/pip install -r requirements.txt
```

On Windows, use `venv\Scripts\python.exe`.

## Run

Use two terminals:

```bash
# terminal 1 — model + live API
./api.sh

# terminal 2 — microphone console
./web.sh
```

On Windows use `api.bat` / `web.bat`. Open <http://127.0.0.1:8081> for the microphone console. Use
<http://127.0.0.1:8081/file.html> when you want to transcribe a recording
instead.

The first API start downloads the model (about 1 GB) if it was skipped during
setup. Whisper small on CPU can be slower than real time, especially with live
partials enabled. A GPU makes the experience much smoother.

## Live mode

The browser captures microphone samples with Web Audio, converts them to
16-bit mono PCM, and sends them over a WebSocket. The server resamples them to
Whisper's 16 kHz rate and applies an energy/RMS voice gate:

1. sound above the threshold starts a phrase, including 300 ms of pre-roll;
2. about 700 ms of trailing silence ends it;
3. the accumulated phrase can be re-decoded as a live partial;
4. a final decode emits one locked-in transcript segment.

### WebSocket protocol

Open:

```text
ws://127.0.0.1:8001/ws/transcribe
  ?language=auto
  &task=transcribe
  &partials=1
  &sample_rate=16000
```

Send binary frames containing signed, little-endian, mono 16-bit PCM. A text
`{"type":"stop"}` frame ends the session and flushes the current phrase.

The server emits JSON:

| Type | Meaning |
| --- | --- |
| `ready` | Protocol, model, VAD and resampling settings |
| `status` | `listening`, `speech`, `processing`, `stopped` |
| `partial` | Current provisional transcript for this phrase |
| `final` | Final text, phrase timing and processing time |
| `error` | Recoverable or fatal error details |

## Complete-file API

Interactive docs: <http://127.0.0.1:8001/docs>

```bash
curl -s http://127.0.0.1:8001/api/health | jq

curl -X POST http://127.0.0.1:8001/api/transcribe \
  -F 'file=@test/sample.wav' \
  -F 'language=auto' \
  -F 'task=transcribe' \
  -F 'timestamps=sentence'
```

Response fields include `text`, `duration`, `processing_seconds`, `model`,
`device`, and optional `timestamps`. The `timestamps` field accepts `none` or
`sentence`; `word` is accepted only when the loaded checkpoint has alignment
heads.

### Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/health` | `starting`, `loading`, `ready` or `error` |
| `GET` | `/api/meta` | Languages, tasks, live protocol and limits |
| `POST` | `/api/transcribe` | Multipart file to transcript JSON |
| `POST` | `/api/reload` | Retry after a failed load |
| `WS` | `/ws/transcribe` | Application-level live transcription |
| `GET` | `/docs` | OpenAPI/Swagger UI |

## Configuration

| Variable | Default | Notes |
| --- | --- | --- |
| `STT_MODEL` | `openai/whisper-small` | Hugging Face repo or local model folder |
| `STT_API_HOST` / `STT_API_PORT` | `127.0.0.1` / `8001` | API bind address |
| `STT_WEB_HOST` / `STT_WEB_PORT` | `127.0.0.1` / `8081` | Static UI bind address |
| `STT_DEVICE` | `auto` | `cpu`, `cuda`, `cuda:0`, or `mps` |
| `STT_DTYPE` | `auto` | CUDA defaults to fp16; CPU uses fp32 |
| `STT_PARTIAL_INTERVAL` | `1.2` | Seconds between live partial decodes |
| `STT_VAD_THRESHOLD` | `0.01` | RMS voice gate; raise it in noisy rooms |
| `STT_SILENCE_MS` | `700` | Silence that ends a phrase |
| `STT_MAX_SEGMENT_S` | `28` | Maximum phrase length |
| `STT_MAX_UPLOAD_MB` | `50` | Complete-file upload limit |

### Remote backend

If the model API runs on another machine, open the web UI and choose **Change
API** in the footer. The dialog accepts a full HTTP/HTTPS base URL, tests the
connection, and remembers the choice in local storage. Reverse-proxy path
prefixes are supported, for example `https://server.example/stt`.

You can also pass the backend once with:

```text
http://127.0.0.1:8081/?api=http://192.168.1.20:8001
```

For live mode, the browser converts the HTTP base to the matching `ws://` or
`wss://` WebSocket URL.

## Notes and limitations

- Whisper is not natively streaming. Partials are repeated decodes of the
  current bounded phrase, not token streaming.
- The voice gate is intentionally simple. Very quiet speech may need a lower
  threshold; noisy rooms may need a higher one.
- Local-only APIs use wildcard CORS and have no authentication. Do not expose
  them directly to the internet.
- The microphone console needs a browser that supports Web Audio and either
  AudioWorklet or ScriptProcessor.

## Licenses

Application code is supplied under the included Apache-2.0 license.
`openai/whisper-small` is Apache-2.0. Review the model card before relying on
transcription in high-stakes or sensitive contexts.
