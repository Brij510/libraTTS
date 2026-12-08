"""Report CSS rules that can no longer match anything on a page.

A selector is dead when its subject (right-most compound) names a class, id
or tag that the page no longer contains. Ancestor compounds must also still
name classes/ids that exist. State classes (`is-loading`, `is-active`, ...)
applied from JavaScript count as existing.

Rules nested inside conditional group rules (`@media`, `@supports`, ...) are
checked too, so a rule left behind in a responsive block is still reported.
A rule whose selector list is only partly dead is reported as such, naming
the selector parts that can never match.

Usage:
    python tools/find_dead_css.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

PAIRS = [
    ("TTS/web", "index.html", "style.css", ["app.js"]),
    ("STT/web", "index.html", "style.css", ["app.js"]),
    ("STT/web", "file.html", "file.css", ["file.js"]),
    ("STT-Slow/web", "index.html", "style.css", ["app.js"]),
    ("STT-Slow/web", "live.html", "live.css", ["live.js"]),
]

ROOT = Path(__file__).resolve().parents[1]

COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
HTML_CLASS_RE = re.compile(r"""class\s*=\s*["']([^"']*)["']""")
HTML_ID_RE = re.compile(r"""id\s*=\s*["']([^"']+)["']""")
HTML_TAG_RE = re.compile(r"""<\s*([A-Za-z][\w-]*)""")
JS_CLASSLIST_RE = re.compile(r"""classList\.(?:add|remove|toggle|contains)\(\s*["'`]([^"'`]+)["'`]""")
JS_QUERY_RE = re.compile(r"""querySelector(?:All)?\(\s*["']([^"']+)["']""")
JS_LITERAL_RE = re.compile(r"""["'][^"']*\.([A-Za-z][\w-]*)[^"']*["']""")
JS_CLASSNAME_RE = re.compile(r"""className\s*=\s*["']([^"']*)["']""")
JS_GETID_RE = re.compile(r"""getElementById\(\s*["']([^"']+)["']""")
JS_DOLLAR_RE = re.compile(r"""\$\(\s*["']([^"']+)["']""")
JS_STATE_RE = re.compile(r"""["'`]\s*(is-[a-z0-9-]+)""")
JS_CREATE_RE = re.compile(r"""createElement\(\s*["']([A-Za-z][\w-]*)["']""")

# A simple selector: optional # or . prefix followed by a name.
SIMPLE_RE = re.compile(r"""(?<![\w#.-])([#.]?)([A-Za-z][\w-]*)""")
COMPOUND_SPLIT_RE = re.compile(r"\s*[>+~]\s*|\s+")

# At-rules whose body contains ordinary style rules.
GROUP_AT_RULES = {"media", "supports", "container", "layer", "scope"}


def _match_brace(css: str, start: int, end: int) -> int:
    """Return the index of the `}` closing the `{` at `start`."""
    depth = 0
    i = start
    while i < end:
        if css[i] == "{":
            depth += 1
        elif css[i] == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return end


def css_rules(css: str) -> list[tuple[int, str]]:
    """Return (line, selector) for each leaf style rule, comments removed.

    Rules inside `@media` / `@supports` / ... are included; the at-rule
    itself is not, so every returned selector is a real style rule.
    """
    css = COMMENT_RE.sub(" ", css)
    rules: list[tuple[int, str]] = []
    _collect_rules(css, 0, len(css), rules)
    return rules


def _collect_rules(css: str, start: int, end: int, rules: list[tuple[int, str]]) -> None:
    i = start
    sel_start = start
    while i < end:
        ch = css[i]
        if ch == "{":
            selector = css[sel_start:i].strip()
            block_end = _match_brace(css, i, end)
            if selector.startswith("@"):
                name = re.match(r"@([A-Za-z-]+)", selector)
                if name and name.group(1).lower() in GROUP_AT_RULES:
                    _collect_rules(css, i + 1, block_end, rules)
            else:
                rules.append((css.count("\n", 0, sel_start) + 1, selector))
            i = block_end + 1
            sel_start = i
            continue
        i += 1


def page_tokens(html: str, js: str) -> tuple[set[str], set[str], set[str]]:
    """Return (tags, ids, classes) referenced by the page."""
    tags = {t.lower() for t in HTML_TAG_RE.findall(html)}
    tags.update(t.lower() for t in JS_CREATE_RE.findall(js))
    ids = set(HTML_ID_RE.findall(html))
    classes: set[str] = set()
    for value in HTML_CLASS_RE.findall(html):
        classes.update(value.split())
    for value in JS_CLASSNAME_RE.findall(js):
        classes.update(value.split())
    for value in JS_CLASSLIST_RE.findall(js):
        classes.update(value.split())
    classes.update(JS_LITERAL_RE.findall(js))
    classes.update(JS_STATE_RE.findall(js))
    ids.update(JS_GETID_RE.findall(js))
    ids.update(JS_DOLLAR_RE.findall(js))
    for query in JS_QUERY_RE.findall(js):
        classes.update(re.findall(r"\.([A-Za-z][\w-]*)", query))
        ids.update(re.findall(r"#([A-Za-z][\w-]*)", query))
    return tags, ids, classes


def compound_parts(compound: str) -> tuple[list[str], list[str], list[str]]:
    """Split one compound selector into (tags, ids, classes)."""
    compound = re.sub(r"::?[A-Za-z-]+(\([^)]*\))?", " ", compound)
    compound = re.sub(r"\[[^\]]*\]", " ", compound)
    tags: list[str] = []
    ids: list[str] = []
    classes: list[str] = []
    for prefix, name in SIMPLE_RE.findall(compound):
        if prefix == ".":
            classes.append(name)
        elif prefix == "#":
            ids.append(name)
        else:
            tags.append(name.lower())
    return tags, ids, classes


def selector_part_is_live(part: str, tags: set[str], ids: set[str], classes: set[str]) -> bool:
    """True when one comma-separated selector can match the page."""
    part = part.strip()
    if not part:
        return False
    compounds = [c for c in COMPOUND_SPLIT_RE.split(part) if c]
    if not compounds:
        return False
    for compound in compounds:
        ctags, cids, cclasses = compound_parts(compound)
        if any(t not in tags for t in ctags):
            return False
        if any(i not in ids for i in cids):
            return False
        if any(c not in classes for c in cclasses):
            return False
    return True


def split_selector(selector: str) -> list[str]:
    """Split a selector list on commas that are not inside brackets or parens."""
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for ch in selector:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        current.append(ch)
    parts.append("".join(current))
    return [p.strip() for p in parts if p.strip()]


def main() -> int:
    total = 0
    for folder, page, sheet, scripts in PAIRS:
        base = ROOT / folder
        css = (base / sheet).read_text(encoding="utf-8")
        html = (base / page).read_text(encoding="utf-8")
        js = "\n".join((base / name).read_text(encoding="utf-8") for name in scripts)
        tags, ids, classes = page_tokens(html, js)

        dead: list[tuple[int, str]] = []
        partial: list[tuple[int, str, list[str]]] = []
        for line, selector in css_rules(css):
            parts = split_selector(selector)
            if not parts:
                continue
            live = [p for p in parts if selector_part_is_live(p, tags, ids, classes)]
            if not live:
                dead.append((line, selector))
            elif len(live) < len(parts):
                dead_parts = [p for p in parts if p not in live]
                partial.append((line, selector, dead_parts))

        print(f"\n=== {folder}/{sheet}  (page: {page}) ===")
        if dead or partial:
            total += len(dead) + len(partial)
            if dead:
                print("-- dead rules --")
                for line, selector in dead:
                    print(f"    {line}: {selector}")
            if partial:
                print("-- partly dead rules (remove the dead selector part) --")
                for line, selector, dead_parts in partial:
                    joined = ", ".join(dead_parts)
                    print(f"    {line}: {selector}   -> dead: {joined}")
        else:
            print("-- no dead rules --")
    print(f"\ntotal dead rules: {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
