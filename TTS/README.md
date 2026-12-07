# Libra TTS — local studio

A small front end and HTTP API around [Libra TTS](https://huggingface.co/Ekam/Libra-TTS),
running privately on your machine with ONNX Runtime (CPU).

- **API** — FastAPI on `http://127.0.0.1:8000`, started with `./api.sh`
- **Web UI** — plain HTML/CSS/JS on `http://127.0.0.1:8080`, started with `./web.sh`
- **Streaming** — `POST /api/stream` returns WAV chunks sentence by sentence, so playback starts early
- No build step, no accounts, and no text ever leaves the machine after setup.

> **Model:** this repository contains only the local API and web UI. The speech
> model itself ([Ekam/Libra-TTS](https://huggingface.co/Ekam/Libra-TTS)) is
> downloaded from the Hugging Face Hub on first run and is licensed
> Apache-2.0 by its authors.

```
libraTTS/
├── run.py           # cross-platform launcher: api | web | test
├── setup.sh         # Linux/macOS setup: venv + packages + model + test takes
├── setup.bat        # Windows setup
├── api.sh / api.bat # start the API
├── web.sh / web.bat # start the web UI
├── api/
│   └── server.py   # FastAPI app + model singleton
├── web/
│   ├── index.html
│   ├── style.css
│   ├── app.js
│   └── serve.py    # static server with no-cache headers
├── test/
│   ├── generate.py # renders the sample takes through the API
│   └── *.wav       # rendered test scripts
└── venv/           # Python environment (created by setup)
```

## Requirements

- Python 3.10–3.14 (3.14 recommended; ONNX Runtime does not yet publish Python 3.15 wheels)
- About 2 GB of free disk for the ONNX model
- Any CPU; a GPU is not required

## Setup

The setup script creates the virtual environment, installs everything, downloads
the model and renders the test takes.

| Platform | Command |
| --- | --- |
| Linux / macOS | `./setup.sh` |
| Windows | `setup.bat` |

On Windows, `setup.bat` automatically finds an installed Python 3.10–3.14
interpreter (newest first) instead of blindly using `python`, which may point
to Python 3.15 and fail because no ONNX Runtime wheel exists for it. If
[`uv`](https://docs.astral.sh/uv/) is installed, the script can download a
managed Python 3.14 automatically. You can also select an interpreter
explicitly:

```bat
setup.bat --python "C:\Path\To\Python\python.exe"
```

The script:

1. creates `venv/`,
2. installs `libra-tts[onnx,ja]`, `fastapi` and `uvicorn`,
3. downloads the ONNX model (1–2 GB, once) into `~/.cache/huggingface/hub` and
   prints the available voices, languages, styles and tags,
4. starts the API, waits for `/api/health` to report **ready** and renders the
   17 test takes through `/api/synthesize` — so a successful setup also proves
   the API works.

Useful flags: `--skip-model` (skip the download, it happens on the first API
start) and `--skip-tests` (skip the test takes). Rendering all takes takes
about 8 minutes on a 4-core CPU.

To do the steps by hand:

```bash
python3 -m venv venv
venv/bin/pip install "libra-tts[onnx,ja] @ https://github.com/ekambrar100/Libra-TTS/archive/refs/heads/main.zip"
venv/bin/pip install fastapi uvicorn
```

On Windows, use `venv\Scripts\python.exe` in place of `venv/bin/pip`, or just
run `setup.bat`.

`api.sh` / `api.bat` also installs `fastapi`/`uvicorn` automatically if they are missing.

## Run

Use two terminals from this folder:

```bash
# terminal 1 — model + HTTP API
./api.sh

# terminal 2 — static web UI
./web.sh
```

On Windows use `api.bat` / `web.bat`. The `.sh` scripts run unchanged on Linux
and macOS (bash 3.2+, the version macOS ships); the `.bat` files are the
Windows equivalents. Both are thin wrappers around `run.py`, so the same code
path runs everywhere:

```bash
# Linux/macOS
venv/bin/python run.py api     # API  -> http://127.0.0.1:8000
venv/bin/python run.py web     # web  -> http://127.0.0.1:8080
venv/bin/python run.py test    # boot the API, check it, render the test takes

# Windows
venv\Scripts\python.exe run.py api
venv\Scripts\python.exe run.py web
venv\Scripts\python.exe run.py test
```

Open <http://127.0.0.1:8080>.

On the first API start, the ONNX model (about 1.7 GB) is downloaded from the
Hugging Face Hub into `~/.cache/huggingface/hub`. Loading takes roughly 30–60 s
on a 4-core CPU. The web page polls the API while this happens and enables the
**Generate speech** button when the model is ready.

### Keep the servers running in the background (optional)

On Linux with systemd you can run both as user services, so they start with
your session and restart themselves if they crash:

```bash
mkdir -p ~/.config/systemd/user
# unit files: ExecStart=<repo>/venv/bin/python <repo>/run.py api  (and ... web)
systemctl --user daemon-reload
systemctl --user enable --now libra-api libra-web
systemctl --user status libra-api libra-web
```

Stop them with `systemctl --user stop libra-api libra-web`, or just kill the
processes: `pkill -f "run.py api"` and `pkill -f "run.py web"`.

## Using the web UI

- Pick one of the eight voices, a language (or leave it on auto-detect), and a style.
- `Slow` / `Fast` pace only applies together with a style.
- **Advanced settings** exposes temperature, the pause between sentences, and the seed.
- Inline tags supplied by the model (for example `<laugh>` or `<sigh>`) can be
  inserted at the cursor from the *Insert* row.
- Finished takes are listed under **Recent takes**; the download link saves a WAV.
- Preferences and your draft are kept in the browser's local storage.
- Use `Ctrl`/`Cmd` + `Enter` to generate.

## API

Interactive docs: <http://127.0.0.1:8000/docs>

```bash
curl -s http://127.0.0.1:8000/api/health | jq
curl -s http://127.0.0.1:8000/api/meta | jq

curl -X POST http://127.0.0.1:8000/api/synthesize \
  -H 'Content-Type: application/json' \
  -d '{"text":"Hello from Libra. It can keep a secret.","voice":"nina","style":"warm"}' \
  --output hello.wav
```

### Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Load state: `starting`, `loading`, `ready` or `error` |
| `GET` | `/api/meta` | Voices, languages, styles, paces, tags and limits |
| `POST` | `/api/synthesize` | JSON body → one complete `audio/wav` response |
| `POST` | `/api/stream` | JSON body → chunked `audio/wav` (one chunk per sentence) |
| `POST` | `/api/reload` | Retry loading after a failed load |
| `GET` | `/docs` | OpenAPI / Swagger UI |

### `POST /api/synthesize` body

| Field | Type | Default | Notes |
| --- | --- | --- | --- |
| `text` | string | required | Up to `LIBRA_MAX_CHARS` (2000 by default) |
| `voice` | string | model default (`nina`) | `nina sofia aliya maya omar jon bob sam` |
| `lang` | string | `auto` | ISO code, or `auto` to detect each sentence |
| `style` | string | none | `warm cheerful excited sad frightened calm serious wry tender whispering dramatic documentary` |
| `pace` | string | none | `slow` or `fast`; requires a style |
| `seed` | integer | `0` | Same seed + settings reproduce a take |
| `temperature` | number | model default | 0.05–2.0 (UI offers 0.1–1.2) |
| `gap` | number | `0.3` | Seconds of silence between utterances |

Useful response headers: `X-Audio-Seconds`, `X-Generation-Seconds`,
`X-Backend`, `X-Sample-Rate` and `Content-Disposition`.

Python example:

```python
import requests

response = requests.post(
    "http://127.0.0.1:8000/api/synthesize",
    json={"text": "Okay, you win.", "voice": "jon", "style": "wry"},
    timeout=600,
)
response.raise_for_status()
open("jon.wav", "wb").write(response.content)
```

## Streaming (`POST /api/stream`)

Same request body as `/api/synthesize`, plus one optional field:

| Field | Type | Default | Notes |
| --- | --- | --- | --- |
| `chunk` | string | `sentence` | `sentence` → one WAV chunk per sentence; `utterance` → model-native groups |

The response is `audio/wav` sent with chunked transfer encoding. **Each chunk is
a complete, self-contained WAV file** and is flushed the moment that sentence is
synthesized, so playback can start after roughly one sentence instead of after
the whole script. Gaps between sentences are sent as their own silent chunk.

```bash
curl -N -X POST http://127.0.0.1:8000/api/stream \
  -H 'Content-Type: application/json' \
  -d '{"text":"Hello from Libra. It can keep a secret. Okay, you win.","voice":"jon","style":"wry"}' \
  --output libra-stream.wav
```

`-N` disables curl's output buffering. The saved file contains several
concatenated WAV files; most players handle that, and clients that want one
single WAV can concatenate the PCM payloads themselves.

Play each chunk as it arrives (Python):

```python
import requests

with requests.post(
    "http://127.0.0.1:8000/api/stream",
    json={"text": "Hello from Libra. It can keep a secret.", "voice": "nina"},
    stream=True,
    timeout=600,
) as response:
    for chunk in response.iter_content(chunk_size=8192):
        # each chunk is a complete WAV - decode and play it in order
        play(chunk)
```

Play each chunk as it arrives (browser):

```javascript
const response = await fetch("http://127.0.0.1:8000/api/stream", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(payload),
});
const reader = response.body.getReader();
const context = new AudioContext();
for (;;) {
  const { done, value } = await reader.read();
  if (done) break;
  const buffer = await context.decodeAudioData(value.buffer);
  const source = context.createBufferSource();
  source.buffer = buffer;
  source.connect(context.destination);
  source.start();
}
```

On a 4-core CPU a sentence takes roughly 5–7 s to synthesize, so the first
sentence is audible after about that long and the rest follows sentence by
sentence. Requests are serialized: one synthesis at a time per server.

## Mixing languages in one script

Keep `lang` on **`auto`** (the default). The API splits the script into
sentences, detects the script of each sentence, and synthesizes every language
run separately — so **each language is spoken in its own accent** (Hindi
sentences with Hindi pronunciation, English with English, Mandarin with
Mandarin) while the voice character stays the same.

```json
{
  "text": "Okay, you won't believe what just happened! <laugh> आज सुबह मैंने अपनी पहली नौकरी की चिट्ठी खोली, और मेरे हाथ काँप रहे थे। I read it three times, just to be sure. <short pause> उन्होंने मुझे चुन लिया, सच में चुन लिया! I'm so happy right now. मैं शब्दों में बता ही नहीं सकता।",
  "voice": "aliya",
  "style": "cheerful",
  "lang": "auto"
}
```

Rules:

- Switch language **between** sentences — one language per sentence. Mixing
  inside a sentence (`"आज I got the job."`) is read as one language and comes
  out wrong.
- Never force `lang="en"` (or any other code) on a mixed script: it applies to
  every sentence and mispronounces the foreign parts.
- Keep the punctuation — it is what tells the model where the switch is. A tag
  may sit next to a switch (`<short pause> उन्होंने मुझे चुन लिया`).
- Auto-detection is by script: Devanagari → Hindi, Han → Chinese, Kana →
  Japanese, Hangul → Korean, Cyrillic → Russian, Arabic → Arabic/Urdu,
  Bengali → Bengali, Gurmukhi → Punjabi, Latin letters → English.
- Latin-script languages (de, fr, es, it, pt, id) cannot be detected
  automatically — send those as their own request with an explicit `lang`.
- Sample take: `test/15-mixed-hindi-english_aliya_cheerful.wav`.

## Prompt guide (built into the UI)

Click **Prompt guide** in the header. A dialog opens with a complete, copyable
reference containing:

- How to write a script the model performs best (punctuation as pauses,
  phonetic respelling, one style per request, tags inline, sentence-per-utterance tips)
- All 8 voices with character notes (e.g. `nina` warm narrator, `jon` dry and
  characterful, `omar` rich and resonant)
- All 12 styles with the emotion each conveys, plus which pace pairs with them
- All 16 languages, with the script that auto-detects each one
- All 22 inline tags with what each sounds like (`<gasp>`, `<long pause>`, `<sob>` …)
- A recipe for getting the best output (emotion → style, temperature/seed guidance)
- How to mix languages in one script (keep `lang="auto"`, one language per
  sentence, each with its own accent) — with a worked English/Hindi example
- The streaming API: `POST /api/stream`, the chunk modes and curl/Python/JS examples
- Your **current** voice/style/pace/language selection and draft text
- A ready-to-run `curl` command and Python snippet targeting your API URL

**Copy prompt** puts the whole thing on the clipboard — paste it into any AI
chat to plan a script, or run the API call as-is. **Save .md** writes it to a
file instead. If the browser blocks clipboard access, the guide is selected for
you so `Ctrl`/`Cmd` + `C` still works.

## Configuration

Environment variables are read by `api.sh` / `web.sh` at start:

| Variable | Default | Meaning |
| --- | --- | --- |
| `LIBRA_API_HOST` | `127.0.0.1` | API bind address |
| `LIBRA_API_PORT` | `8000` | API port |
| `LIBRA_WEB_HOST` | `127.0.0.1` | Web UI bind address |
| `LIBRA_WEB_PORT` | `8080` | Web UI port |
| `LIBRA_BACKEND` | `onnx` | `onnx`, `cuda`, `mlx` or `auto` |
| `LIBRA_MODEL` | `Ekam/Libra-TTS` | Local model folder or HF repo id |
| `LIBRA_THREADS` | auto | ONNX Runtime intra-op thread count |
| `LIBRA_MAX_CHARS` | `2000` | Maximum characters per synthesis request |

Example:

```bash
LIBRA_API_PORT=9000 ./api.sh
LIBRA_API_PORT=9000 LIBRA_WEB_PORT=9090 ./web.sh
```

If the API runs on another machine, non-default port, or behind a reverse proxy,
either open the UI with `?api=http://192.168.1.20:9000` or use **Change API** in
the page footer. The dialog accepts a full HTTP/HTTPS base URL, including a
reverse-proxy path prefix such as `https://server.example/tts`, tests the
connection, and remembers the choice in local storage.

To use the UI from another device on the LAN, bind both servers to `0.0.0.0`
(`LIBRA_API_HOST=0.0.0.0 LIBRA_WEB_HOST=0.0.0.0`). There is no authentication,
so only do this on a trusted network.

## Notes and troubleshooting

- **CPU speed** — generation runs at roughly 3–5× real time on a modern 4-core
  CPU; a 30-second script may take 1–2 minutes. The page shows an elapsed timer.
- **“API offline”** — `./api.sh` is not running, or the port differs. Check the
  footer’s API address and start the API, or pass `?api=…`.
- **Model error** — read the message on the page. After fixing the cause (disk,
  network, corrupt cache), press **Retry** to call `/api/reload`.
- **Slow first download** — set `HF_TOKEN` if you hit Hub rate limits.
- **Port already in use** — start with the port variables above.
- **`No matching distribution found for onnxruntime`** — the selected Python
  is too new (currently 3.15+). Run `setup.bat` again; it will select Python
  3.10–3.14, or install Python 3.14 with
  `winget install --exact --id Python.Python.3.14`.
- **No GPU** — the ONNX backend is CPU-only; `cuda`/`mlx` are available if you
  install PyTorch/MLX backends instead.

## Test takes

`test/` holds 17 rendered takes (15 scripts plus two temperature variants of
the sarcasm script) generated with seed `0`. Each file is named
`<number>-<slug>_<voice>_<style>[_<pace>][_temp].wav`; `test/manifest.json` and
`test/README.md` list the exact settings, durations and generation times.

They are rendered **through the API**, so a successful run also proves the
server works:

```bash
# Linux/macOS
venv/bin/python run.py test        # boots the API if needed, pings it, renders all
venv/bin/python run.py test 15     # only take 15 (and refreshes the manifest)
venv/bin/python test/generate.py   # only works with an API that is already running

# Windows
venv\Scripts\python.exe run.py test
venv\Scripts\python.exe run.py test 15
venv\Scripts\python.exe test\generate.py
```

The generator first pings `/api/health`; it refuses to run unless the API
answers `ready`. Add `--wait 300` to wait for the model to finish loading.

## License

This project is released under the [Apache License 2.0](LICENSE).

The speech model is **not** part of this repository — [Ekam/Libra-TTS](https://huggingface.co/Ekam/Libra-TTS)
is downloaded from the Hugging Face Hub at runtime and is licensed Apache-2.0
by its authors. The sample WAV files in `test/` are outputs of that model and
are covered by the same license.
