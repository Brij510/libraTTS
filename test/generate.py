"""Generate the test scripts through the local Libra TTS API.

Usage:
    ./api.sh                 # in another terminal
    venv/bin/python test/generate.py

Writes one WAV per take into this folder plus manifest.json / README.md.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

API = os.environ.get("LIBRA_API", "http://127.0.0.1:8000")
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
]

# Extra takes of #4 to hear the temperature difference.
VARIANTS = [
    (4, "sarcasm", "jon", "wry", "", "auto", 0.3, "Oh, wonderful. <sigh> Another meeting that could have been an email."),
    (4, "sarcasm", "jon", "wry", "", "auto", 0.8, "Oh, wonderful. <sigh> Another meeting that could have been an email."),
]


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
    path = os.path.join(HERE, name)
    with open(path, "wb") as handle:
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


def write_manifest(records: list[dict]) -> None:
    with open(os.path.join(HERE, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump({"api": API, "takes": records}, handle, indent=2, ensure_ascii=False)

    lines = [
        "# Test takes",
        "",
        f"Generated with `{API}` (Libra TTS, ONNX Runtime). Seed `0`, gap `0.3 s`.",
        "Re-create every file with `venv/bin/python test/generate.py`.",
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
    try:
        with urllib.request.urlopen(f"{API}/api/health", timeout=10.0) as response:
            health = json.loads(response.read())
    except OSError as error:
        print(f"error: cannot reach the API at {API} ({error}). Start it with ./api.sh", file=sys.stderr)
        return 1
    if health.get("state") != "ready":
        print(f"error: model is not ready ({health.get('state')}). Try again in a moment.", file=sys.stderr)
        return 1
    print(f"API ready ({health.get('backend')}), generating {len(SCRIPTS) + len(VARIANTS)} takes…\n", flush=True)

    records = []
    for script in SCRIPTS:
        records.append(synthesize(*script))
    for variant in VARIANTS:
        records.append(synthesize(*variant))

    write_manifest(records)
    total_audio = sum(record["audio_seconds"] for record in records)
    total_gen = sum(record["generation_seconds"] for record in records)
    print(f"\n{len(records)} takes · {total_audio:.1f}s of audio · {total_gen:.1f}s of generation")
    print(f"written to {HERE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
