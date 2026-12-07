"""Report CSS rules that can no longer match anything on a page.

A selector is dead when its subject (right-most compound) names a class, id
or tag that the page no longer contains. Ancestor compounds must also still
name classes/ids that exist. State classes (`is-loading`, `is-active`, ...)
applied from JavaScript count as existing.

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
JS_CLASSNAME_RE = re.compile(r"""className\s*=\s*["']([^"']+)["']""")
JS_GETID_RE = re.compile(r"""getElementById\(\s*["']([^"']+)["']""")
JS_DOLLAR_RE = re.compile(r"""\$\(\s*["']([^"']+)["']""")
JS_STATE_RE = re.compile(r"""["'`]\s*(is-[a-z0-9-]+)""")
JS_CREATE_RE = re.compile(r"""createElement\(\s*["']([A-Za-z][\w-]*)["']""")

# A simple selector: optional # or . prefix followed by a name.
SIMPLE_RE = re.compile(r"""(?<![\w#.-])([#.]?)([A-Za-z][\w-]*)""")
COMPOUND_SPLIT_RE = re.compile(r"\s*[>+~]\s*|\s+")


def css_rules(css: str) -> list[tuple[int, str]]:
    """Return (line, selector) for each top-level rule, comments removed."""
    css = COMMENT_RE.sub(" ", css)
    rules: list[tuple[int, str]] = []
    i = 0
    n = len(css)
    depth = 0
    sel_start = 0
    block_start = 0
    while i < n:
        ch = css[i]
        if ch == "{":
            if depth == 0:
                sel_start, block_start = sel_start, i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                selector = css[sel_start:block_start].strip()
                rules.append((css.count("\n", 0, sel_start) + 1, selector))
                sel_start = i + 1
            elif depth < 0:
                depth = 0
        i += 1
    return rules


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


def selector_is_live(selector: str, tags: set[str], ids: set[str], classes: set[str]) -> bool:
    """True when at least one comma-separated selector can match the page."""
    for part in selector.split(","):
        part = part.strip()
        if not part:
            continue
        compounds = [c for c in COMPOUND_SPLIT_RE.split(part) if c]
        if not compounds:
            continue
        ok = True
        for compound in compounds:
            ctags, cids, cclasses = compound_parts(compound)
            if any(t not in tags for t in ctags):
                ok = False
                break
            if any(i not in ids for i in cids):
                ok = False
                break
            if any(c not in classes for c in cclasses):
                ok = False
                break
        if ok:
            return True
    return False


def main() -> int:
    total = 0
    for folder, page, sheet, scripts in PAIRS:
        base = ROOT / folder
        css = (base / sheet).read_text(encoding="utf-8")
        html = (base / page).read_text(encoding="utf-8")
        js = "\n".join((base / name).read_text(encoding="utf-8") for name in scripts)
        tags, ids, classes = page_tokens(html, js)

        dead: list[tuple[int, str]] = []
        for line, selector in css_rules(css):
            if not selector or selector.startswith("@"):
                continue
            if not selector_is_live(selector, tags, ids, classes):
                dead.append((line, selector))

        print(f"\n=== {folder}/{sheet}  (page: {page}) ===")
        if dead:
            total += len(dead)
            print("-- dead rules --")
            for line, selector in dead:
                print(f"    {line}: {selector}")
        else:
            print("-- no dead rules --")
    print(f"\ntotal dead rules: {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
