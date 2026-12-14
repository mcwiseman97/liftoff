"""The app's own page on a git-pushed website, kept current on each release.

Two optional files in the site repo:
- a details file: JSON (app.json), or a page with front matter (--- YAML or +++ TOML at the top), or a .yml/.toml
  data file. Its version, date, and download fields get the release's values. Only fields already there change, so
  the rest of the page and its formatting stay as they are.
- a changelog: a Markdown file that gets the release's entry, made like the project's own changelog entry.
"""

import datetime
import json
import os
import re

from .util import Fail, read_text, write_text
from . import changelog

FIELDS = {
    "version": ("version", "latest_version", "latestVersion", "app_version"),
    "date": ("updated", "date", "last_updated", "lastUpdated", "release_date", "releaseDate", "released"),
    "download": ("download", "download_url", "downloadURL", "downloadUrl", "download_link"),
}


def _kind(path, text):
    if path.endswith(".json"):
        return "json"
    if path.endswith((".yml", ".yaml")):
        return "yaml"
    if path.endswith(".toml"):
        return "toml"
    if text.startswith("---"):
        return "yaml-front"
    if text.startswith("+++"):
        return "toml-front"
    return ""


def _block(kind, text):
    """(start, end) of the part of the file where the fields live."""
    if kind in ("yaml-front", "toml-front"):
        fence = "---" if kind == "yaml-front" else "+++"
        m = re.match(r"^%s[ \t]*\n(.*?)^%s[ \t]*$" % (re.escape(fence), re.escape(fence)), text, re.S | re.M)
        return (m.start(1), m.end(1)) if m else None
    return (0, len(text))


def _top_level_json(text):
    try:
        data = json.loads(text)
    except ValueError as e:
        raise Fail("The page's details file isn't valid JSON", str(e))
    if not isinstance(data, dict):
        raise Fail("The page's details file isn't a JSON object", "Liftoff changes fields of a JSON object, like "
                   "{\"version\": \"1.0\"}.")
    return data


def fields_in(path):
    """The fields Liftoff would change: {"version": "version", "date": "updated", ...} (meaning -> key)."""
    text = read_text(path)
    kind = _kind(path, text)
    found = {}
    if kind == "json":
        data = _top_level_json(text)
        for meaning, keys in FIELDS.items():
            for k in keys:
                if isinstance(data.get(k), str):
                    found[meaning] = k
                    break
        return found
    span = _block(kind, text)
    if not span:
        return found
    block = text[span[0]:span[1]]
    for meaning, keys in FIELDS.items():
        for k in keys:
            if re.search(r"^%s[ \t]*[:=]" % re.escape(k), block, re.M):
                found[meaning] = k
                break
    return found


def problem(path):
    """Why the details file can't be updated, or "" when it can."""
    if not os.path.isfile(path):
        return "There's no file at %s." % path
    text = read_text(path)
    if not _kind(path, text):
        return ("%s isn't JSON and has no front matter (a --- or +++ block at the top), so Liftoff can't find its "
                "fields." % os.path.basename(path))
    try:
        found = fields_in(path)
    except Fail as e:
        return e.title + ". " + e.message
    if "version" not in found:
        return "%s has no version field (one of: %s)." % (os.path.basename(path), ", ".join(FIELDS["version"]))
    return ""


def _set_json(text, data, key, value):
    old = data[key]
    pat = re.compile(r'("%s"\s*:\s*)%s' % (re.escape(key), re.escape(json.dumps(old, ensure_ascii=False))))
    if not pat.search(text):
        pat = re.compile(r'("%s"\s*:\s*)%s' % (re.escape(key), re.escape(json.dumps(old))))
    return pat.sub(lambda m: m.group(1) + json.dumps(value, ensure_ascii=False), text, count=1)


def _set_line(block, key, value):
    pat = re.compile(r"^(%s[ \t]*[:=][ \t]*)(\"|')?(.*?)\2?([ \t]*(?:#.*)?)$" % re.escape(key), re.M)

    def sub(m):
        q = m.group(2) or ('"' if "=" in m.group(1) or re.search(r"[:#]", value) else "")
        return m.group(1) + q + value + q + m.group(4)

    return pat.sub(sub, block, count=1)


def update_details(path, version, date=None, download=None):
    """Sets the fields that are there. Returns the keys changed."""
    text = read_text(path)
    kind = _kind(path, text)
    found = fields_in(path)
    values = {"version": version, "date": date, "download": download}
    want = {found[k]: v for k, v in values.items() if k in found and v}
    if not want:
        return []
    if kind == "json":
        data = _top_level_json(text)
        new = text
        for key, value in want.items():
            new = _set_json(new, data, key, value)
        check = _top_level_json(new)
        if any(check.get(k) != v for k, v in want.items()):
            # Couldn't change it in place: rewrite the whole file, same indent.
            m = re.search(r"\n([ \t]+)\"", text)
            data.update(want)
            new = json.dumps(data, indent=m.group(1) if m else 2, ensure_ascii=False) + "\n"
    else:
        a, b = _block(kind, text)
        block = text[a:b]
        for key, value in want.items():
            block = _set_line(block, key, value)
        new = text[:a] + block + text[b:]
    if new == text:
        return []
    write_text(path, new)
    return sorted(want)


def update(p, repo, cfg, version, build, notes, download):
    """After the release's files are in the repo: the page's details and changelog. Returns the paths changed."""
    changed = []
    details = (cfg.get("page_file") or "").strip("/")
    if details:
        path = os.path.join(repo, details)
        why = problem(path)
        if why:
            raise Fail("Couldn't update the app's page", why + "\n\nFix it or clear Website page in Settings, then "
                       "click Publish Again.", [("Settings", "settings")])
        if update_details(path, version, datetime.date.today().isoformat(), download):
            changed.append(details)
    log = (cfg.get("page_changelog") or "").strip("/")
    if log and notes:
        path = os.path.join(repo, log)
        before = read_text(path) if os.path.exists(path) else None
        changelog.write_entry(p, path, version, build, notes)
        if read_text(path) != before:
            changed.append(log)
    return changed


def pull_back(p, repo, cfg, bad_version, prev):
    """Undoes a pulled-back release on the page: the previous release's version and download, and no entry."""
    changed = []
    details = (cfg.get("page_file") or "").strip("/")
    path = os.path.join(repo, details) if details else ""
    if path and prev.get("version") and not problem(path):
        dl = ""
        for kind in ("dmg", "zip"):
            dl = next((f.get("url") for f in (prev.get("files") or {}).values() if f.get("kind") == kind and f.get("url")), "")
            if dl:
                break
        if update_details(path, prev["version"], prev.get("date"), dl or None):
            changed.append(details)
    log = (cfg.get("page_changelog") or "").strip("/")
    if log and os.path.exists(os.path.join(repo, log)):
        before = read_text(os.path.join(repo, log))
        changelog.remove_entry_at(p, os.path.join(repo, log), bad_version)
        if read_text(os.path.join(repo, log)) != before:
            changed.append(log)
    return changed


def guess(repo, updates_dir):
    """Likely details and changelog files near the updates folder: (details, changelog), each "" if none."""
    if not repo or not updates_dir:
        return "", ""
    parts = updates_dir.strip("/").split("/")
    for depth in range(len(parts) - 1, 0, -1):
        folder = "/".join(parts[:depth])
        full = os.path.join(repo, folder)
        if not os.path.isdir(full):
            continue
        details = ""
        for name in ("app.json", "index.md", "_index.md", "index.html", "page.json", "data.json", "app.yml", "app.yaml"):
            if os.path.isfile(os.path.join(full, name)) and not problem(os.path.join(full, name)):
                details = folder + "/" + name
                break
        log = ""
        for name in ("changelog.md", "CHANGELOG.md", "changes.md", "release-notes.md"):
            if os.path.isfile(os.path.join(full, name)):
                log = folder + "/" + name
                break
        if details or log:
            return details, log
    return "", ""
