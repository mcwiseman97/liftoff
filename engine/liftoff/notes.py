"""Drafting release notes: from commit messages, or with Claude (`claude -p`).

Drafting with Claude sends the commit messages and code changes since the last release to Anthropic through
Claude Code. The window says so before the first draft, and the product setting notes.source can turn it off.
"""

import os
import re
import subprocess

from .util import git, ENV, ROOT, log, which
from . import products, changelog


def base_ref(p, last_version):
    """Where the last release's code is: its tag, else the commit that added its changelog entry."""
    pdir = products.project_dir(p)
    if not last_version:
        return ""
    tag = products.tag_for(p, last_version)
    if git("rev-parse", "-q", "--verify", "refs/tags/" + tag, cwd=pdir).returncode == 0:
        return tag
    rel = p["notes"]["changelog"]
    if rel:
        h = git("log", "-1", "--format=%H", "-S" + last_version, "--", rel, cwd=pdir).stdout.strip()
        if h:
            return h
    return ""


def commit_subjects(p, base):
    pdir = products.project_dir(p)
    rng = ["%s..HEAD" % base] if base else ["-30"]
    r = git("log", "--no-merges", "--format=%s", *rng, cwd=pdir)
    lines = []
    for s in r.stdout.splitlines():
        s = s.strip()
        if not s or re.match(r"^(Merge|Bump|Release|WIP|fixup!|squash!)\b", s, re.I):
            continue
        s = re.sub(r"^\w+(\([^)]*\))?!?:\s*", "", s)  # conventional-commit prefixes
        if s and s not in lines:
            lines.append(s[0].upper() + s[1:])
    return lines[:20]


def changed_files(p, base):
    pdir = products.project_dir(p)
    files = set()
    if base:
        files.update(git("diff", "--name-only", base, cwd=pdir).stdout.split("\n"))
    else:
        files.update(git("diff", "--name-only", "HEAD", cwd=pdir).stdout.split("\n"))
    files.update(git("ls-files", "--others", "--exclude-standard", cwd=pdir).stdout.split("\n"))
    rel = p["notes"]["changelog"]
    return sorted(f for f in files if f and f != rel)


def claude_draft(p, version, kind, base):
    """(ok, lines or message)."""
    if not which("claude"):
        return False, "Claude Code isn't installed on this Mac (claude.com/claude-code), so it can't draft the notes. Write them yourself, or switch the notes to commit messages in Settings."
    pdir = products.project_dir(p)
    kinds = {"major": "big change or redesign", "minor": "new feature"}.get(kind, "fix or polish")
    excludes = [":!*.png", ":!*.jpg", ":!*.icns", ":!*.pdf", ":!*.xcassets", ":!*.lock", ":!*.resolved", ":!Pods"]
    if p["notes"]["changelog"]:
        excludes.append(":!" + p["notes"]["changelog"])
    diff = git("diff", base or "HEAD", "--", ".", *excludes, cwd=pdir).stdout
    subjects = commit_subjects(p, base)
    if not base:
        # The first release: there's nothing to compare with, so the notes introduce the app.
        readme = ""
        for name in ("README.md", "README", "Readme.md"):
            if os.path.isfile(os.path.join(pdir, name)):
                readme = open(os.path.join(pdir, name), errors="replace").read()[:12000]
                break
        prompt = ("You write the release notes for %s, a Mac app.\n"
                  "This is %s %s, its first release, so there is no earlier version: introduce what the app does and its "
                  "main features. Don't describe anything as new, changed, improved, or fixed.\n\nRules:\n"
                  "- 2 to 5 lines, each one sentence, for people trying %s for the first time.\n"
                  "- Plain words. No file names, type names, code, build steps, or developer terms.\n"
                  "%s"
                  "- Reply with only the lines, each starting with \"- \".\n\n"
                  "README:\n%s\n\nCommit messages:\n%s"
                  % (p["app"], p["app"], version, p["app"],
                     ("- " + p["notes"]["guidance"].strip() + "\n") if p["notes"]["guidance"].strip() else "",
                     readme or "(none)", "\n".join(subjects) or "(none)"))
        return _ask_claude(p, prompt)
    prompt = ("You write the release notes for %s, a Mac app.\n"
              "Write the notes for %s %s, a %s release, from the changes below.\n\nRules:\n"
              "- 1 to 5 lines, each one sentence, for the people who use %s: what they can do now, or what got fixed.\n"
              "- Plain words. No file names, type names, code, or developer terms.\n"
              "- Leave out changes people can't notice (refactoring, build tools, scripts, docs), unless nothing else changed.\n"
              "%s"
              "- Reply with only the lines, each starting with \"- \".\n\n"
              "Recent notes, for the tone:\n%s\n\nCommit messages:\n%s\n\nCode changes since the last release:\n%s"
              % (p["app"], p["app"], version, kinds, p["app"],
                 ("- " + p["notes"]["guidance"].strip() + "\n") if p["notes"]["guidance"].strip() else "",
                 changelog.recent(p), "\n".join(subjects) or "(none)", diff[:120000]))
    return _ask_claude(p, prompt)


def _ask_claude(p, prompt):
    try:
        r = subprocess.run(["claude", "-p", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
                            "--output-format", "text"], input=prompt, cwd=ROOT, env=ENV, capture_output=True,
                           text=True, timeout=240)
    except subprocess.TimeoutExpired:
        return False, "Claude took too long. Write the notes yourself, or try again."
    except OSError:
        return False, "Claude Code couldn't start. Write the notes yourself."
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        log(p["id"], "claude draft failed: %s" % out[:300])
        if re.search(r"authenticat|log ?in|sign ?in", out, re.I):
            return False, "Claude isn't signed in on this Mac. Run  claude  in Terminal once and sign in; until then, write the notes yourself."
        return False, "Claude couldn't draft the notes (%s). Write them yourself." % out.strip()[:140]
    lines = [re.sub(r"^\s*[-*•]\s+", "", l).strip() for l in r.stdout.splitlines() if re.match(r"^\s*[-*•]\s+", l)]
    if not lines:
        return False, "Claude's reply had no notes in it. Write them yourself, or try again."
    return True, lines


def commits_draft(p, base):
    lines = commit_subjects(p, base)
    if not lines:
        return False, "There are no commit messages since the last release to start from. Write the notes yourself."
    return True, lines
