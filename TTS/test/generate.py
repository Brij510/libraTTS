r"""Generate the test scripts through the local Libra TTS API.

The API is the single source of truth: the script pings ``/api/health`` first,
so a successful run also proves the server is up and the model is loaded.

Usage:
    venv/bin/python test/generate.py             # every take (Linux/macOS)
    venv\Scripts\python.exe test\generate.py     # every take (Windows)
    venv/bin/python test/generate.py 15          # only take number 15
    venv/bin/python test/generate.py --wait 300  # wait up to 300 s for the model

The API must be running (``./api.sh``). ``python run.py test`` starts it for
you, renders the takes and stops it again.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

API = os.environ.get("LIBRA_API") or "http://{}:{}".format(
    os.environ.get("LIBRA_API_HOST", "127.0.0.1"),
    os.environ.get("LIBRA_API_PORT", "8000"),
)
HERE = os.path.dirname(os.path.abspath(__file__))

# number, slug, voice, style, pace, lang, temperature, text
SCRIPTS = [
    (1, "bedtime-story", "nina", "warm", "slow", "auto", 0.5,
     "Once upon a time, in a quiet little village, a lantern glowed in every window. "
     "<short pause> And every night, the whole town slept soundly."),
    (2, "scared", "sofia", "frightened", "", "auto", 0.5,
     "Did you hear that? <short pause> Something is moving in the hallway. <gasp> The door... it's opening."),
    (3, "hype", "sam", "excited", "fast", "auto", 0.5,
     "We did it! <laugh> The model is live, and it sounds incredible!"),
    (4, "sarcasm", "jon", "wry", "", "auto", 0.5,
     "Oh, wonderful. <sigh> Another meeting that could have been an email."),
    (5, "whisper", "maya", "whispering", "", "auto", 0.5,
     "Shh. <breath> Keep your voice down. Everyone is finally asleep."),
    (6, "documentary", "omar", "documentary", "", "auto", 0.5,
     "Deep beneath the ocean, the water is cold, dark, and perfectly still. "
     "Life here moves slowly, and nothing is wasted."),
    (7, "morning-cheer", "aliya", "cheerful", "fast", "auto", 0.5,
     "Good morning! The sun is out, the coffee is hot, and today is going to be great!"),
    (8, "grave-warning", "bob", "serious", "", "auto", 0.5,
     "Listen carefully. <long pause> This is not a drill, and we have very little time."),
    (9, "sad", "maya", "sad", "slow", "auto", 0.5,
     "I still keep your letter. <sob> I read it every night, even now."),
    (10, "tender", "nina", "tender", "", "auto", 0.5,
     "Come here, little one. <breath> You're safe now, and I'm not going anywhere."),
    (11, "theatrical", "sofia", "dramatic", "slow", "auto", 0.8,
     "And then, <long pause> from the darkness, a single voice began to sing."),
    (12, "mixed-languages", "aliya", "cheerful", "", "auto", 0.5,
     "Hello, how are you? नमस्ते, आप कैसे हैं? 你好，很高兴见到你。"),
    (13, "spanish", "nina", "warm", "", "es", 0.5,
     "Hola, ¿cómo estás? Espero que tengas un día maravilloso."),
    (14, "phonetic-respelling", "bob", "documentary", "", "en", 0.5,
     "The pianist Michael Nye-man composed the score."),
    (15, "mixed-hindi-english", "aliya", "cheerful", "", "auto", 0.5,
     "Okay, you won't believe what just happened! <laugh> "
     "आज सुबह मैंने अपनी पहली नौकरी की चिट्ठी खोली, और मेरे हाथ काँप रहे थे। "
     "I read it three times, just to be sure. <short pause> "
     "उन्होंने मुझे चुन लिया, सच में चुन लिया! I'm so happy right now. "
     "मैं शब्दों में बता ही नहीं सकता।"),
]

# Extra takes of #4 to hear the temperature difference.
VARIANTS = [
    (4, "sarcasm", "jon", "wry", "", "auto", 0.3, "Oh, wonderful. <sigh> Another meeting that could have been an email."),
    (4, "sarcasm", "jon", "wry", "", "auto", 0.8, "Oh, wonderful. <sigh> Another meeting that could have been an email."),
]

ALL_TAKES = SCRIPTS + VARIANTS


def ping() -> dict | None:
    """The API's health report, or None when it is not reachable."""
    try:
        with urllib.request.urlopen(f"{API}/api/health", timeout=10.0) as response:
            return json.loads(response.read())
    except (OSError, ValueError):
        return None


def wait_for_api(timeout: float) -> dict:
    """Wait until the API reports ``ready``."""
    deadline = time.monotonic() + timeout
    last = ""
    while True:
        health = ping()
        if health:
            state = health.get("state", "?")
            if state == "ready":
                return health
            if state == "error":
                raise RuntimeError(f"the API failed to load the model: {health.get('message', '')}")
            last = state
        elif last:
            last = "not reachable"
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"the API was not ready within {timeout:.0f} s (last state: {last or 'no answer'})")
        print(f"  waiting for the API (state: {last or 'starting'})...", flush=True)
        time.sleep(min(5.0, remaining))


def filename(number: int, slug: str, voice: str, style: str, pace: str, temperature: float) -> str:
    parts = [f"{number:02d}-{slug}", voice, style]
    if pace:
        parts.append(pace)
    if temperature != 0.5:
        parts.append(f"temp{temperature:g}".replace(".", "_"))
    return "_".join(parts) + ".wav"


def synthesize(number, slug, voice, style, pace, lang, temperature, text) -> dict:
    payload = {
        "text": text,
        "voice": voice,
        "lang": lang,
        "style": style,
        "pace": pace or None,
        "seed": 0,
        "temperature": temperature,
        "gap": 0.3,
    }
    request = urllib.request.Request(
        f"{API}/api/synthesize",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=900.0) as response:
        audio = response.read()
        headers = response.headers
    elapsed = time.perf_counter() - started

    name = filename(number, slug, voice, style, pace, temperature)
    with open(os.path.join(HERE, name), "wb") as handle:
        handle.write(audio)

    record = {
        "file": name,
        "number": number,
        "slug": slug,
        "voice": voice,
        "style": style,
        "pace": pace or "natural",
        "lang": lang,
        "temperature": temperature,
        "seed": 0,
        "text": text,
        "audio_seconds": round(float(headers.get("X-Audio-Seconds", 0)), 2),
        "generation_seconds": round(float(headers.get("X-Generation-Seconds", 0)), 2),
        "wall_seconds": round(elapsed, 2),
        "bytes": len(audio),
    }
    print(
        f"{record['file']:<46} {record['audio_seconds']:>6.2f}s audio  "
        f"{record['generation_seconds']:>6.2f}s gen",
        flush=True,
    )
    return record


def load_existing_manifest() -> list[dict]:
    path = os.path.join(HERE, "manifest.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle).get("takes", [])
    except (OSError, ValueError):
        return []


def write_manifest(records: list[dict]) -> None:
    records = sorted(records, key=lambda record: (record["number"], record["temperature"]))
    with open(os.path.join(HERE, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump({"api": API, "takes": records}, handle, indent=2, ensure_ascii=False)

    lines = [
        "# Test takes",
        "",
        f"Generated through the local API (`{API}/api/synthesize`, Libra TTS on ONNX Runtime). "
        "Seed `0`, gap `0.3 s`.",
        "Re-create every file with `venv\\Scripts\\python.exe test\\generate.py` on Windows,",
        "or `venv/bin/python test/generate.py` on Linux/macOS.",
        "",
        "| # | File | Voice | Style | Pace | Lang | Temp | Audio | Gen |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for record in records:
        lines.append(
            f"| {record['number']} | `{record['file']}` | {record['voice']} | {record['style']} | "
            f"{record['pace']} | {record['lang']} | {record['temperature']} | "
            f"{record['audio_seconds']} s | {record['generation_seconds']} s |"
        )
    lines += ["", "## Scripts", ""]
    for record in records:
        lines += [f"**{record['number']} · {record['slug']}**", "", f"> {record['text']}", ""]
    with open(os.path.join(HERE, "README.md"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))


def main() -> int:
    args = sys.argv[1:]
    only = {int(arg) for arg in args if arg.isdigit()}
    wait = 0.0
    if "--wait" in args:
        index = args.index("--wait")
        try:
            wait = float(args[index + 1])
        except (IndexError, ValueError):
            print("error: --wait needs a number of seconds", file=sys.stderr)
            return 1

    health = ping()
    if health is None:
        if wait <= 0:
            print(
                f"error: no API at {API}. Start it with ./api.sh (or run 'python run.py test').",
                file=sys.stderr,
            )
            return 1
        health = wait_for_api(wait)
    elif health.get("state") != "ready":
        if wait <= 0:
            print(
                f"error: the API at {API} is '{health.get('state')}', not 'ready'. "
                "Wait for it to finish loading, or pass --wait 300.",
                file=sys.stderr,
            )
            return 1
        health = wait_for_api(wait)

    print(f"API ready ({health.get('backend')}), rendering through {API}/api/synthesize\n", flush=True)

    takes = [take for take in ALL_TAKES if not only or take[0] in only]
    if not takes:
        print("nothing to do", file=sys.stderr)
        return 1
    print(f"Rendering {len(takes)} take(s)...\n", flush=True)

    records = []
    if only:
        records = [record for record in load_existing_manifest() if record["number"] not in only]
    for take in takes:
        records.append(synthesize(*take))

    write_manifest(records)
    total_audio = sum(record["audio_seconds"] for record in records)
    total_gen = sum(record["generation_seconds"] for record in records)
    print(f"\n{len(records)} takes * {total_audio:.1f}s of audio * {total_gen:.1f}s of generation")
    print(f"written to {HERE}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (TimeoutError, RuntimeError) as error:
        print(f"error: {error}", file=sys.stderr)
        raise SystemExit(1)
    except urllib.error.URLError as error:
        print(f"error: the API request failed: {error}", file=sys.stderr)
        raise SystemExit(1)
