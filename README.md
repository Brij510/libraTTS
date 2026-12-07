# Local speech studio workspace

This folder contains three independent local apps:

| Folder | What it does | Default API | Default UI |
| --- | --- | --- | --- |
| `TTS/` | Libra TTS text-to-speech studio | `127.0.0.1:8000` | `127.0.0.1:8080` |
| `STT/` | Fast STT with Whisper small: live microphone plus file mode | `127.0.0.1:8001` | `127.0.0.1:8081` |
| `STT-Slow/` | Accurate STT with Whisper large-v3-turbo: file mode plus live console | `127.0.0.1:8010` | `127.0.0.1:8090` |

Each app has its own virtual environment, setup scripts, API and web UI. Read
the README inside the folder you want to run.

Model files are downloaded from Hugging Face into the shared user cache, so
repeat setup runs and sibling apps can reuse them.

Every web frontend has a **Change API** dialog in its footer. It accepts a full
HTTP/HTTPS backend URL, including a reverse-proxy path, so the browser can run
locally while the model API runs on another machine or server.

## Maintenance checks

`tools/` holds a few small scripts that keep the hand-written frontends tidy.
Run them from the repository root with any Python 3:

```bash
python tools/find_dead_css.py        # CSS rules that can no longer match a page
python tools/find_orphan_vars.py     # CSS custom properties that are never used
python tools/check_html_structure.py # unclosed or mis-nested HTML elements
python tools/check_contrast.py       # WCAG contrast of the footer text and button
```

All four should report zero problems before you commit a front-end change.
