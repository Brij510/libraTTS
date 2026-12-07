"""Check WCAG contrast for the footer controls on every front-end page.

Reads the real stylesheets, resolves the colours that apply to the footer
note and the "Change API" button, and reports the contrast ratios.

Usage:
    python tools/check_contrast.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PAGES = [
    ("TTS/web", "index.html", "style.css"),
    ("STT/web", "index.html", "style.css"),
    ("STT/web", "file.html", "file.css"),
    ("STT-Slow/web", "index.html", "style.css"),
    ("STT-Slow/web", "live.html", "live.css"),
]

COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
RULE_RE = re.compile(r"([^{}]+)\{([^{}]*)\}", re.S)
COLOR_RE = re.compile(
    r"rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,/\s]+([\d.%]+))?\s*\)"
)
HEX_RE = re.compile(r"#([0-9a-fA-F]{3,8})\b")


def parse_color(value: str) -> tuple[float, float, float, float] | None:
    value = value.strip()
    match = COLOR_RE.search(value)
    if match:
        r, g, b = (float(match.group(i)) for i in (1, 2, 3))
        alpha = match.group(4)
        if alpha is None:
            a = 1.0
        elif alpha.endswith("%"):
            a = float(alpha[:-1]) / 100
        else:
            a = float(alpha)
        return r, g, b, a
    match = HEX_RE.search(value)
    if match:
        digits = match.group(1)
        if len(digits) == 3:
            digits = "".join(c * 2 for c in digits)
        if len(digits) == 6:
            r, g, b = (int(digits[i : i + 2], 16) for i in (0, 2, 4))
            return r, g, b, 1.0
        if len(digits) == 8:
            r, g, b, a = (int(digits[i : i + 2], 16) for i in (0, 2, 4, 6))
            return r, g, b, a / 255
    return None


def stylesheet(folder: str, sheet: str) -> str:
    return (ROOT / folder / sheet).read_text(encoding="utf-8")


def rules(css: str) -> list[tuple[str, str]]:
    css = COMMENT_RE.sub(" ", css)
    out = []
    for match in RULE_RE.finditer(css):
        selector = " ".join(match.group(1).split())
        body = match.group(2)
        if selector.startswith("@"):
            continue
        out.append((selector, body))
    return out


def body_declarations(body: str) -> list[tuple[str, str]]:
    out = []
    for part in body.split(";"):
        if ":" not in part:
            continue
        name, _, value = part.partition(":")
        name = name.strip()
        if name:
            out.append((name, value.strip()))
    return out


def tokens(css: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for selector, body in rules(css):
        if selector != ":root":
            continue
        for name, value in body_declarations(body):
            if name.startswith("--"):
                found[name] = value
    return found


def declarations(css: str, selector: str, prop: str) -> list[str]:
    values = []
    for sel, body in rules(css):
        for part in sel.split(","):
            if part.strip() != selector:
                continue
            for name, value in body_declarations(body):
                if name == prop:
                    values.append(value)
    return values


def last(values: list[str]) -> str | None:
    return values[-1] if values else None


def resolve(value: str | None, variables: dict[str, str]) -> tuple[float, float, float, float] | None:
    if value is None:
        return None
    match = re.search(r"var\(\s*(--[A-Za-z0-9_-]+)", value)
    if match:
        replacement = variables.get(match.group(1))
        if replacement is None:
            return None
        value = value.replace(match.group(0), replacement)
    return parse_color(value)


def blend(top: tuple[float, float, float, float], bottom: tuple[float, float, float, float]) -> tuple[float, float, float]:
    a = top[3]
    return (
        top[0] * a + bottom[0] * (1 - a),
        top[1] * a + bottom[1] * (1 - a),
        top[2] * a + bottom[2] * (1 - a),
    )


def luminance(rgb: tuple[float, ...]) -> float:
    def linear(channel: float) -> float:
        channel = channel / 255
        return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(foreground: tuple[float, ...], background: tuple[float, ...]) -> float:
    light, dark = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def check(folder: str, page: str, sheet: str) -> list[tuple[str, float, float]]:
    css = stylesheet(folder, sheet)
    variables = tokens(css)

    page_bg = None
    for name in ("--bg", "--paper"):
        page_bg = resolve(variables.get(name), variables)
        if page_bg is not None:
            break
    if page_bg is None:
        return []

    results: list[tuple[str, float, float]] = []

    # Footer line (model name, API URL) and the footer note.
    footer_color = resolve(last(declarations(css, ".site-footer", "color")), variables)
    if footer_color is not None:
        results.append(("footer text", ratio(blend(footer_color, page_bg), page_bg), 4.5))

    note_value = last(declarations(css, ".footer-note", "color"))
    if note_value is None:
        note_value = last(declarations(css, ".site-footer .footer-note", "color"))
    if note_value is None:
        note_value = variables.get("--muted-2")
    note = resolve(note_value, variables)
    note_opacity = float(last(declarations(css, ".footer-note", "opacity")) or "1")
    if note is not None:
        dimmed = (note[0], note[1], note[2], note[3] * note_opacity)
        results.append(("footer note", ratio(blend(dimmed, page_bg), page_bg), 4.5))

    btn_color = resolve(last(declarations(css, ".api-config-button", "color")), variables)
    btn_bg = resolve(last(declarations(css, ".api-config-button", "background")), variables)
    btn_border = resolve(last(declarations(css, ".api-config-button", "border")), variables)
    if btn_color is None or btn_bg is None or btn_border is None:
        return results

    button_surface = blend(btn_bg, page_bg)
    results.append(("button label", ratio(blend(btn_color, button_surface), button_surface), 4.5))

    # The border is the button's boundary: it must read against the page
    # outside and against the button fill inside.
    border_outside = blend(btn_border, page_bg)
    border_inside = blend(btn_border, button_surface)
    results.append(
        (
            "button border",
            min(ratio(border_outside, page_bg), ratio(border_inside, button_surface)),
            3.0,
        )
    )
    return results


def main() -> int:
    failed = 0
    for folder, page, sheet in PAGES:
        results = check(folder, page, sheet)
        print(f"\n=== {folder}/{page} ({sheet}) ===")
        if not results:
            print("  (could not resolve colours)")
            failed += 1
            continue
        for label, value, minimum in results:
            ok = value >= minimum
            failed += 0 if ok else 1
            print(f"  {'PASS' if ok else 'FAIL'}  {label:<13} {value:5.2f}:1 (needs {minimum}:1)")
    print(f"\ntotal failures: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
