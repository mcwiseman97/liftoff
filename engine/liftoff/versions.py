"""Version and build numbers: suggesting the next ones, and writing them wherever the project keeps them.

Writing finds every definition whose value is the current one: a literal Info.plist value, xcconfig files,
the project file (.pbxproj or Xcode 27's JSON project.xcproj), and XcodeGen's project.yml. Then it reads the
build settings again to prove the change took.
"""

import datetime
import glob
import os
import re

from .util import Fail, git, run, read_text, write_text, vtuple, is_build_number
from . import products, xcode

KINDS = [("patch", "Fix or polish", "1.4.1 → 1.4.2"), ("minor", "New feature", "1.4.1 → 1.5.0"),
         ("major", "Big change or redesign", "1.4.1 → 2.0.0")]


def next_version(p, current, kind):
    style = p["version"]["style"]
    if style == "calendar":
        today = datetime.date.today()
        prefix = "%d.%d" % (today.year, today.month)
        parts = str(current).split(".")
        if ".".join(parts[:2]) == prefix and len(parts) > 2 and parts[2].isdigit():
            return "%s.%d" % (prefix, int(parts[2]) + 1)
        return prefix + ".1"
    if style == "manual":
        return current
    nums = (list(vtuple(current)) + [0, 0, 0])[:3] if vtuple(current) != (-1,) else [0, 0, 0]
    if kind == "major":
        return "%d.0.0" % (nums[0] + 1)
    if kind == "minor":
        return "%d.%d.0" % (nums[0], nums[1] + 1)
    return "%d.%d.%d" % (nums[0], nums[1], nums[2] + 1)


def next_build(p, project_build, last_build):
    """The build number for the next release: always above the last released one (Sparkle compares them)."""
    scheme = p["version"]["build"]
    last = vtuple(last_build) if last_build not in ("", None, 0, "0") else (0,)
    if scheme == "date":
        n = int(datetime.date.today().strftime("%Y%m%d")) * 100 + 1
        if (n,) <= last:
            n = last[0] + 1
        return str(n)
    if scheme == "commits":
        r = git("rev-list", "--count", "HEAD", cwd=products.project_dir(p))
        n = int(r.stdout.strip()) + 1 if r.returncode == 0 and r.stdout.strip().isdigit() else 1
        if (n,) <= last:
            n = last[0] + 1
        return str(n)
    # increment (and manual, as a suggestion): one more than the higher of the project's and the last release's.
    cur = vtuple(project_build)
    top = max(cur, last) if cur != (-1,) else last
    if len(top) == 1:
        return str(top[0] + 1)
    return ".".join(str(x) for x in top[:-1]) + "." + str(top[-1] + 1)


def check_numbers(version, build, last_version, last_build):
    if not re.fullmatch(r"\d+(\.\d+){0,3}", version or ""):
        raise Fail("Check the version", "\"%s\" isn't a version number. Use numbers with dots, like 1.4.2." % version)
    if not is_build_number(build):
        raise Fail("Check the build number", "\"%s\" isn't a build number. Use a whole number like 42 (or numbers "
                   "with dots, like 1.4.2)." % build)
    if last_build and vtuple(build) <= vtuple(last_build):
        raise Fail("The build number must go up", "Build %s isn't higher than the last release's (%s). Sparkle only "
                   "offers an update whose build number is higher than the installed one." % (build, last_build))


# ------------------------------------------------------------------ writing

def _plist_literal(path, key):
    r = run(["/usr/libexec/PlistBuddy", "-c", "Print :%s" % key, path])
    return r.stdout.strip() if r.returncode == 0 else None


def _set_plist(path, key, value):
    return run(["plutil", "-replace", key, "-string", value, path]).returncode == 0


def _replace_in(path, key, old, new):
    """Replaces `key = old` (and quoted or JSON/YAML forms) in one file. True if it changed anything."""
    text = read_text(path)
    if not text:
        return False
    o = re.escape(old)
    if path.endswith(".pbxproj"):
        pattern = r'(\b%s\s*=\s*)("?)%s\2(\s*;)' % (key, o)
        repl = lambda m: '%s%s%s%s%s' % (m.group(1), m.group(2), new, m.group(2), m.group(3))
    elif path.endswith(".xcproj") or path.endswith(".json"):
        pattern = r'("%s"\s*:\s*)"%s"' % (key, o)
        repl = lambda m: '%s"%s"' % (m.group(1), new)
    elif path.endswith(".xcconfig"):
        pattern = r'(?m)^(\s*%s(?:\[[^\]]*\])?\s*=\s*)%s(\s*(?://.*)?)$' % (key, o)
        repl = lambda m: '%s%s%s' % (m.group(1), new, m.group(2))
    elif path.endswith(".yml") or path.endswith(".yaml"):
        pattern = r'''(?m)^(\s*%s\s*:\s*)(["']?)%s\2(\s*(?:#.*)?)$''' % (key, o)
        repl = lambda m: '%s%s%s%s%s' % (m.group(1), m.group(2), new, m.group(2), m.group(3))
    else:
        return False
    new_text, n = re.subn(pattern, repl, text)
    if n and new_text != text:
        write_text(path, new_text)
        return True
    return False


def candidate_files(p):
    pdir = products.project_dir(p)
    pf = products.project_path(p)
    files = []
    projects = [pf] if pf.endswith(".xcodeproj") else glob.glob(os.path.join(pdir, "*.xcodeproj"))
    for proj in projects:
        files += [f for f in (os.path.join(proj, "project.pbxproj"), os.path.join(proj, "project.xcproj")) if os.path.exists(f)]
    files += xcode.version_files(pdir, "xcconfig")
    for y in ("project.yml", "project.yaml"):
        if os.path.exists(os.path.join(pdir, y)):
            files.append(os.path.join(pdir, y))
    return files


def write(p, version, build):
    """Sets the version and build. Returns the files it changed (relative to the project folder)."""
    s = xcode.settings(p)
    cur_v, cur_b = xcode.versions(p, s)
    changed = set()
    plist = xcode.info_plist_path(p, s)
    pairs = (("CFBundleShortVersionString", "MARKETING_VERSION", cur_v, version),
             ("CFBundleVersion", "CURRENT_PROJECT_VERSION", cur_b, build))
    for plist_key, setting, old, new in pairs:
        if old == new:
            continue
        literal = _plist_literal(plist, plist_key) if plist and os.path.exists(plist) else None
        if literal is not None and "$" not in literal:
            if _set_plist(plist, plist_key, new):
                changed.add(plist)
            continue
        hit = False
        for f in candidate_files(p):
            if _replace_in(f, setting, old, new):
                changed.add(f)
                hit = True
        if not hit:
            raise Fail("Couldn't set the %s" % ("version" if setting == "MARKETING_VERSION" else "build number"),
                       "Liftoff looked for %s = %s in the project file, xcconfig files, project.yml, and Info.plist, and "
                       "didn't find it. Set it to %s in Xcode (target › General › Identity), then click Check Again."
                       % (setting, old, new))
    xcode.forget(p)
    got_v, got_b = xcode.versions(p, xcode.settings(p, fresh=True))
    if (got_v, got_b) != (version, build):
        raise Fail("The version didn't take", "After the change, Xcode still reads version %s (build %s), not %s (%s). "
                   "Something else sets it (a build phase or a different xcconfig). Set it in Xcode, then Check Again."
                   % (got_v, got_b, version, build))
    pdir = products.project_dir(p)
    return sorted(os.path.relpath(f, pdir) for f in changed)
