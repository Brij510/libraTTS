r"""Transcribe the bundled sample through the local Libra STT API.

The API is the single source of truth: this script checks ``/api/health`` first,
POSTs ``test/sample.wav`` to ``/api/transcribe`` and requires non-empty text, so
a successful run also proves the server, the audio decoder and the model work.

Usage:
    venv/bin/python test/transcribe.py                 # Linux/macOS
    venv\Scripts\python.exe test\transcribe.py         # Windows
    venv/bin/python test/transcribe.py --wait 300      # wait for model loading
    venv/bin/python test/transcribe.py --file other.wav --language en
    venv/bin/python test/transcribe.py --no-timestamps

The API must be running (``./api.sh``). ``python run.py test`` starts it for
you, waits until it is ready, runs this script and stops it again.

The report is written to ``test/transcribe-report.json`` and is git-ignored.
It contains the full JSON response, so the transcript itself can be inspected
even when the console cannot display non-ASCII text.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
import wave
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_API = os.environ.get("STT_API") or "http://{}:{}".format(
    os.environ.get("STT_API_HOST", "127.0.0.1"),
    os.environ.get("STT_API_PORT", "8001"),
)


def ascii_safe(text: str) -> str:
    """Printable on a Windows cp1252 console without mangling the report."""
    return str(text).encode("ascii", "backslashreplace").decode("ascii")


def api_health(api: str) -> dict | None:
    try:
        with urllib.request.urlopen(f"{api}/api/health", timeout=10.0) as response:
            return json.loads(response.read())
    except (OSError, ValueError):
        return None


def wait_until_ready(api: str, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    last = ""
    while True:
        health = api_health(api)
        if health:
            state = health.get("state", "?")
            if state == "ready":
                return health
            if state == "error":
                raise RuntimeError(
                    "the API failed to load the model: "
                    + str(health.get("error") or health.get("message") or "")
                )
            last = state
        else:
            last = "not reachable"
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"the API was not ready within {timeout:.0f} s "
                f"(last state: {last or 'no answer'})"
            )
        print(f"  waiting for the API (state: {last or 'starting'})...", flush=True)
        time.sleep(min(3.0, remaining))


def sample_info(path: Path) -> dict:
    with wave.open(str(path), "rb") as handle:
        frames = handle.getnframes()
        rate = handle.getframerate()
        channels = handle.getnchannels()
        width = handle.getsampwidth()
    return {
        "path": str(path),
        "bytes": path.stat().st_size,
        "duration": round(frames / rate, 2) if rate else None,
        "sample_rate": rate,
        "channels": channels,
        "sample_width": width,
    }


def multipart(fields: dict[str, str], filename: str, content: bytes) -> tuple[bytes, str]:
    boundary = "----libra-stt-" + uuid.uuid4().hex
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: audio/wav\r\n\r\n"
        ).encode("utf-8")
    )
    parts.append(content)
    parts.append(f"\r\n--{boundary}--\r\n".encode("ascii"))
    return b"".join(parts), boundary


def post_transcribe(
    api: str,
    path: Path,
    language: str,
    task: str,
    timestamps: bool,
) -> dict:
    body, boundary = multipart(
        {
            "language": language,
            "task": task,
            "timestamps": "true" if timestamps else "false",
        },
        path.name,
        path.read_bytes(),
    )
    request = urllib.request.Request(
        f"{api}/api/transcribe",
        data=body,
        method="POST",
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=900.0) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {exc.code} from the API: {detail}") from exc
    payload["client_elapsed_seconds"] = round(time.perf_counter() - started, 2)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Transcribe the sample through the Libra STT API")
    parser.add_argument("--api", default=DEFAULT_API, help="API base URL")
    parser.add_argument("--file", type=Path, default=HERE / "sample.wav", help="audio file to send")
    parser.add_argument("--language", default="auto", help="Whisper ISO code or 'auto'")
    parser.add_argument(
        "--task", default="transcribe", choices=("transcribe", "translate"),
        help="transcribe in the spoken language, or translate to English",
    )
    parser.add_argument(
        "--timestamps", default="sentence",
        choices=("none", "sentence", "word"),
        help="sentence-level, word-level or no timestamps",
    )
    parser.add_argument(
        "--no-timestamps", dest="timestamps", action="store_const", const="none",
        help="shortcut for --timestamps none",
    )
    parser.add_argument("--wait", type=float, default=0.0, help="seconds to wait for model loading")
    parser.add_argument(
        "--report", type=Path, default=HERE / "transcribe-report.json",
        help="where to write the JSON report",
    )
    args = parser.parse_args(argv)
    api = args.api.rstrip("/")

    health = api_health(api)
    if not health:
        print(f"error: the API at {api} is not reachable.", file=sys.stderr)
        print("       Start it with ./api.sh (Linux/macOS) or api.bat (Windows).", file=sys.stderr)
        return 1
    if health.get("state") != "ready":
        if args.wait > 0:
            health = wait_until_ready(api, args.wait)
        elif health.get("state") == "error":
            print(
                "error: the model failed to load: "
                + ascii_safe(health.get("error") or health.get("message") or ""),
                file=sys.stderr,
            )
            return 1
        else:
            print(
                f"error: the model is not ready yet (state: {health.get('state')}). "
                "Retry with --wait 300.",
                file=sys.stderr,
            )
            return 1

    if not args.file.exists():
        print(f"error: sample not found: {args.file}", file=sys.stderr)
        return 1
    try:
        info = sample_info(args.file) if args.file.suffix.lower() == ".wav" else {
            "path": str(args.file), "bytes": args.file.stat().st_size,
        }
    except (OSError, wave.Error) as exc:
        print(f"error: could not inspect {args.file}: {exc}", file=sys.stderr)
        return 1

    print(f"API         : {api}")
    print(f"Model       : {health.get('model')} on {health.get('device')} ({health.get('dtype')})")
    print(f"Sample      : {info.get('path')}")
    if "duration" in info:
        print(
            "              {:} s, {:} Hz, {:} channel(s)".format(
                info.get("duration"), info.get("sample_rate"), info.get("channels")
            )
        )
    print(f"Language    : {args.language}")
    print(f"Task        : {args.task}")
    print("Uploading and transcribing...", flush=True)

    try:
        result = post_transcribe(
            api, args.file, args.language, args.task, args.timestamps
        )
    except Exception as exc:  # noqa: BLE001 - shown to the user
        print(f"error: transcription failed: {ascii_safe(exc)}", file=sys.stderr)
        return 1

    text = str(result.get("text") or "").strip()
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "api": api,
        "health": health,
        "sample": info,
        "request": {
            "language": args.language,
            "task": args.task,
            "timestamps": args.timestamps,
        },
        "response": result,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print("")
    print("Transcript  : " + (ascii_safe(text) if text else "(empty)"))
    print(f"Audio       : {result.get('duration')} s")
    print(f"Processing  : {result.get('processing_seconds')} s (server)")
    stamps = result.get("timestamps") or []
    print(f"Timestamps  : {'yes, ' + str(len(stamps)) + ' chunk(s)' if stamps else 'no'}")
    print(f"Report      : {args.report}")

    if not text:
        print("error: the API returned empty text.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
