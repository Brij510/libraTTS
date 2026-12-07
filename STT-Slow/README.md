# Whisper STT — accurate local transcription

A small front end and HTTP API around
[`openai/whisper-large-v3-turbo`](https://huggingface.co/openai/whisper-large-v3-turbo),
running privately on your machine with PyTorch and Transformers.

- **API** — FastAPI on `http://127.0.0.1:8010`, started with `./api.sh`
- **Web UI** — file transcription studio on `http://127.0.0.1:8090`, started with `./web.sh`
- **Live UI** — microphone console at `/live.html` using the same turbo model
- **Long audio** — sequential or chunked decoding for recordings longer than 30 seconds
- **Output** — plain text, sentence timestamps, JSON and SRT (word timestamps are exposed only for checkpoints with alignment heads)
- No build step, no accounts, and audio never leaves the machine after setup.

> **Model:** this repository contains only the local API and UI. Whisper
> large-v3-turbo is a pruned version of Whisper large-v3 with **809M
> parameters** and **4 decoder layers** instead of 32. It is substantially
> faster than large-v3 with minor quality degradation, and is MIT licensed.

```text
STT-Slow/
├── run.py             # cross-platform launcher: api | web | test
├── setup.sh / .bat    # venv + packages + optional model + test
├── api.sh / api.bat   # start the API
├── web.sh / web.bat   # start the web UI
├── api/server.py      # FastAPI app and Whisper model singleton
├── web/               # build-free file studio plus live console
└── test/              # sample file and API smoke test
```

## Requirements

- Python 3.11–3.14 (3.13 or 3.14 recommended; current PyTorch wheels target 3.11+)
- About 4–6 GB of disk for PyTorch plus the model
- Any CPU works, but slow mode means slow on CPU
- A CUDA GPU with the appropriate PyTorch build is much faster

## Setup

| Platform | Command |
| --- | --- |
| Linux / macOS | `./setup.sh` |
| Windows | `setup.bat` |

The setup script creates a fresh `venv/`, installs the model and API
dependencies, downloads Whisper large-v3-turbo, then transcribes
`test/sample.wav` through the API. A successful setup proves the model,
decoder and HTTP endpoint work.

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
# terminal 1 — model + HTTP API
./api.sh

# terminal 2 — transcription studio
./web.sh
```

On Windows use `api.bat` / `web.bat`. Open <http://127.0.0.1:8090> for file transcription. Use
<http://127.0.0.1:8090/live.html> for microphone mode. Turbo live mode is best
on a GPU; on CPU it can fall well behind real speech.

The first API start downloads the model (about 1.6 GB) if it was skipped during
setup. The UI polls `/api/health` while this happens. On CPU, a transcript can
take longer than the recording; this app does not pretend otherwise.

## Using the studio

1. Drop in a WAV, FLAC, OGG, MP3, M4A, AAC, WebM or MP4 file.
2. Pick **Auto-detect** or force a language.
3. Choose **Transcribe** or **Translate to English**.
4. Choose no or sentence timestamps. Word timing appears only when the loaded
   checkpoint provides alignment heads.
5. Keep the long-form window at 30 seconds for speed, or select **Sequential**
   when accuracy matters more than time.

The transcript view supports copy, `.txt`, full `.json`, and `.srt` export.

## API

Interactive docs: <http://127.0.0.1:8010/docs>

```bash
curl -s http://127.0.0.1:8010/api/health | jq
curl -s http://127.0.0.1:8010/api/meta | jq

curl -X POST http://127.0.0.1:8010/api/transcribe \
  -F 'file=@recording.wav' \
  -F 'language=auto' \
  -F 'task=transcribe' \
  -F 'timestamps=sentence' \
  -F 'chunk_length=30'
```

### `POST /api/transcribe`

| Field | Default | Notes |
| --- | --- | --- |
| `file` | required | Audio file, 200 MB by default |
| `language` | `auto` | ISO code; omit/auto for detection |
| `task` | `transcribe` | `transcribe` or `translate` |
| `timestamps` | `none` | `none` or `sentence`; `word` only when supported |
| `chunk_length` | server default | `0`–`30`; `0` is sequential |

The response includes `text`, `language`, `language_name`, `task`,
`duration_seconds`, `processing_seconds`, `model`, `device` and `segments`.

### Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/health` | `starting`, `loading`, `ready` or `error` |
| `GET` | `/api/meta` | Languages, tasks, timestamp modes and limits |
| `POST` | `/api/transcribe` | Multipart audio to transcript JSON |
| `POST` | `/api/reload` | Retry after a failed load |
| `WS` | `/ws/transcribe` | Live microphone transcription |
| `GET` | `/docs` | OpenAPI/Swagger UI |

## Decoding behavior

The model card's guarded decoding setup is enabled by default:

- greedy decoding with temperature fallback;
- compression ratio, log-probability and no-speech guards;
- one request at a time and batch size 1 unless configured otherwise;
- 30-second chunked long-form decoding by default, with an accuracy-first
  sequential option.

## Configuration

| Variable | Default | Notes |
| --- | --- | --- |
| `STT_MODEL` | `openai/whisper-large-v3-turbo` | Repo id or local model folder |
| `STT_API_HOST` / `STT_API_PORT` | `127.0.0.1` / `8010` | API bind address |
| `STT_WEB_HOST` / `STT_WEB_PORT` | `127.0.0.1` / `8090` | Static UI bind address |
| `STT_DEVICE` | `auto` | `cpu`, `cuda`, `cuda:0`, etc. |
| `STT_DTYPE` | `auto` | CUDA defaults to fp16; CPU uses fp32 |
| `STT_BATCH_SIZE` | `1` | Keep at 1 for accuracy |
| `STT_CHUNK_LENGTH` | `30` | Long-form window; `0` uses sequential decoding |
| `STT_MAX_UPLOAD_MB` | `200` | Upload limit |
| `STT_LANGUAGE` / `STT_TASK` | `auto` / `transcribe` | Server defaults |
| `STT_PARTIAL_INTERVAL` | `2.5` | Seconds between live partial decodes |
| `STT_VAD_THRESHOLD` | `0.01` | RMS voice gate for live mode |
| `STT_SILENCE_MS` | `800` | Silence that ends a live phrase |
| `STT_MAX_SEGMENT_S` | `28` | Maximum live phrase length |

### Remote backend

If the model API runs on another machine, open the web UI and choose **Change
API** in the footer. The dialog accepts a full HTTP/HTTPS base URL, tests the
connection, and remembers the choice in local storage. Reverse-proxy path
prefixes are supported, for example `https://server.example/slow-stt`.

You can also pass the backend once with:

```text
http://127.0.0.1:8090/?api=http://192.168.1.20:8010
```

## Notes and limitations

- Even though turbo is faster than large-v3, it is not a live model. For the
  microphone experience, use the sibling `STT/` app with Whisper small.
- Local-only APIs use wildcard CORS and have no authentication. Do not expose
  them directly to the internet.
- Whisper can hallucinate text in quiet, noisy or very short audio. The
  decoding guards help but cannot remove the issue entirely.
- Use care with recordings of people who have not consented to transcription.

## Licenses

Application code is supplied under the included Apache-2.0 license.
`openai/whisper-large-v3-turbo` is MIT licensed. Review its model card before
using transcription in high-stakes or sensitive contexts.
