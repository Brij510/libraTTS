"""Report HTML nesting problems: elements that end up inside a hidden ancestor."""

from __future__ import annotations

import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PAGES = [
    "TTS/web/index.html",
    "STT/web/index.html",
    "STT/web/file.html",
    "STT-Slow/web/index.html",
    "STT-Slow/web/live.html",
]

VOID = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}


class Structure(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, int]] = []
        self.problems: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in VOID:
            return
        self.stack.append((tag, self.getpos()[0]))

    def handle_endtag(self, tag: str) -> None:
        if not self.stack:
            self.problems.append(f"line {self.getpos()[0]}: stray </{tag}>")
            return
        if self.stack[-1][0] != tag:
            self.problems.append(
                f"line {self.getpos()[0]}: </{tag}> but innermost open is "
                f"<{self.stack[-1][0]}> (opened line {self.stack[-1][1]})"
            )
            for index in range(len(self.stack) - 1, -1, -1):
                if self.stack[index][0] == tag:
                    del self.stack[index:]
                    break
            return
        self.stack.pop()


def main() -> int:
    failed = False
    for rel in PAGES:
        parser = Structure()
        parser.feed((ROOT / rel).read_text(encoding="utf-8"))
        leftover = [f"<{tag}> (line {line})" for tag, line in parser.stack]
        if parser.problems or leftover:
            failed = True
            print(f"\n=== {rel} ===")
            for problem in parser.problems:
                print("   mismatch:", problem)
            for item in leftover:
                print("   never closed:", item)
        else:
            print(f"ok  {rel}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
