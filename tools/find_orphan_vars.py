"""Report CSS custom properties that are declared but never referenced.

A variable is orphaned when it appears only on its own `--name:` declaration
line and is never used as `var(--name)` anywhere in the stylesheet.

Usage:
    python tools/find_orphan_vars.py
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHEETS = [
    "TTS/web/style.css",
    "STT/web/style.css",
    "STT/web/file.css",
    "STT-Slow/web/style.css",
    "STT-Slow/web/live.css",
]

DECL_RE = re.compile(r"^\s*(--[A-Za-z0-9_-]+)\s*:", re.M)
USE_RE = re.compile(r"var\(\s*(--[A-Za-z0-9_-]+)")


def main() -> int:
    total = 0
    for rel in SHEETS:
        path = ROOT / rel
        text = path.read_text(encoding="utf-8")
        declared = dict.fromkeys(DECL_RE.findall(text))
        used = set(USE_RE.findall(text))
        orphans = [name for name in declared if name not in used]
        print(f"\n=== {rel} ===")
        if orphans:
            total += len(orphans)
            for name in orphans:
                print(f"    {name}")
        else:
            print("-- no orphaned variables --")
    print(f"\ntotal orphaned variables: {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
