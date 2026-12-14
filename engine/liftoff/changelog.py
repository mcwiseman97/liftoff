"""The changelog file (optional) and release notes in HTML and Markdown.

An entry is a heading made from the product's template (default "## {version} — {date}") followed by "- " lines.
New entries go below the line "<!-- new versions go below this line -->" if the file has it, otherwise above
the newest entry, otherwise at the end of the file's title block.
"""

import datetime
import html
import os
import re

from .util import read_text, write_text
from . import products

MARKER = "<!-- new versions go below this line -->"


def _heading(p, version, build):
    return products.fill_name(p["notes"]["heading"] or "## {version} — {date}", p, version, build).rstrip()


def _heading_re(p, version):
    """Matches the heading line of `version`, whatever its date or build."""
    template = p["notes"]["heading"] or "## {version} — {date}"
    level = re.match(r"^(#+)\s", template)
    hashes = level.group(1) if level else "##"
    return re.compile(r"^%s\s+(?:\[)?v?%s(?:\])?(?=[\s(—–-]|$).*$" % (re.escape(hashes), re.escape(version)), re.M)


def entry(p, version):
    """The entry's notes (lines without "- "), or None if there's no entry."""
    path = products.changelog_path(p)
    text = read_text(path)
    m = _heading_re(p, version).search(text)
    if not m:
        return None
    lines = []
    for line in text[m.end():].splitlines()[1:]:
        if re.match(r"^#{1,6}\s", line):
            break
        if re.match(r"^\s*[-*]\s+", line):
            lines.append(re.sub(r"^\s*[-*]\s+", "", line).rstrip())
        elif line.strip() and lines and line.startswith("  "):
            lines[-1] += " " + line.strip()
    return lines


def _without(p, text, version):
    m = _heading_re(p, version).search(text)
    if not m:
        return text
    rest = text[m.end():]
    nxt = re.search(r"^#{1,6}\s", rest[1:], re.M)
    end = m.end() + (nxt.start() + 1 if nxt else len(rest))
    return text[:m.start()] + text[end:]


def set_entry(p, version, build, notes):
    """Writes (or replaces) the entry. Returns the changelog's path, or "" when the product keeps none."""
    path = products.changelog_path(p)
    if not path:
        return ""
    write_entry(p, path, version, build, notes)
    return path


def write_entry(p, path, version, build, notes):
    """The entry in any changelog file (the project's, or the website's copy), made from the product's template."""
    text = read_text(path) if os.path.exists(path) else "# Changelog\n\n"
    text = _without(p, text, version)
    block = _heading(p, version, build) + "\n" + "".join("- %s\n" % n for n in notes) + "\n"
    if MARKER in text:
        head, _, rest = text.partition(MARKER)
        text = head + MARKER + "\n\n" + block + rest.lstrip("\n")
    else:
        level = (re.match(r"^(#+)\s", p["notes"]["heading"] or "##") or re.match("(##)", "##")).group(1)
        m = re.search(r"^%s\s" % re.escape(level), text, re.M)
        if m:
            text = text[:m.start()] + block + text[m.start():]
        else:
            text = text.rstrip("\n") + "\n\n" + block
    write_text(path, re.sub(r"\n{3,}", "\n\n", text))


def remove_entry(p, version):
    path = products.changelog_path(p)
    if path and os.path.exists(path):
        remove_entry_at(p, path, version)


def remove_entry_at(p, path, version):
    write_text(path, _without(p, read_text(path), version))


def recent(p, limit=2500):
    path = products.changelog_path(p)
    text = read_text(path)
    return text.split(MARKER, 1)[-1][:limit]


# ------------------------------------------------------------------ formats

def _inline_html(s):
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', s)
    return s


def notes_html(notes):
    return "<ul>\n%s</ul>\n" % "".join("  <li>%s</li>\n" % _inline_html(n) for n in notes)


def notes_page(p, version, notes):
    """A whole page, for Sparkle's releaseNotesLink."""
    return ("<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width\">"
            "<title>%s %s</title><style>body{font:14px -apple-system,sans-serif;margin:16px;line-height:1.45}"
            "@media(prefers-color-scheme:dark){body{background:#1e1e1e;color:#ddd}a{color:#6af}}</style></head>"
            "<body><h3>%s %s</h3>\n%s</body></html>\n" % (html.escape(p["app"]), version, html.escape(p["app"]), version,
                                                          notes_html(notes)))


def notes_markdown(notes):
    return "".join("- %s\n" % n for n in notes)


def clean(text):
    """Typed notes -> a list of lines (bullets and numbering removed, blank lines dropped)."""
    out = []
    for line in (text or "").splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", line).strip()
        if line:
            out.append(line)
    return out


def today():
    return datetime.date.today().isoformat()
