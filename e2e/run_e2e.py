#!/usr/bin/env python3
"""Liftoff end to end, against a throwaway sample app. Nothing real is touched:

  - everything lives in one temporary folder (LIFTOFF_HOME points Liftoff's settings, state, and logs there)
  - "hosts" are local: a folder, a git "website" whose bare repo deploys on push, a fake gh, and a fake aws,
    all served by a local web server that https://sample.test/ and https://github.com/ are mapped to
  - notarization is skipped (SKIP_NOTARIZE); the paid scenario signs with your Developer ID certificate if this
    Mac has one (local only), else it's skipped
  - the Alfred side is a fake preferences folder with one workflow already using the keyword "bm"

    python3 e2e/run_e2e.py [--keep] [--only folder,site,github,s3] [--sparkle /path/to/Sparkle.framework]

It drives the engine the way the Alfred window does (run.py init/check/act/pulse) and checks the results.
"""

import argparse
import base64
import json
import os
import plistlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
ENGINE = os.path.join(REPO, "engine")
sys.path.insert(0, ENGINE)

ap = argparse.ArgumentParser()
ap.add_argument("--keep", action="store_true", help="keep the temporary folder")
ap.add_argument("--only", default="folder,site,github,gitlab,forgejo,s3,failures,settings,command")
ap.add_argument("--sparkle", default=os.environ.get("LIFTOFF_SPARKLE", ""),
                help="a Sparkle.framework to embed in the sample app (or set LIFTOFF_SPARKLE)")
ap.add_argument("--root", default="")
opts = ap.parse_args()
if not os.path.isdir(os.path.join(opts.sparkle, "Versions")):
    ap.error("give --sparkle /path/to/Sparkle.framework (or set LIFTOFF_SPARKLE)")

ROOT = opts.root or tempfile.mkdtemp(prefix="liftoff-e2e-")
os.makedirs(ROOT, exist_ok=True)
HOME = os.path.join(ROOT, "home")
SERVED = os.path.join(ROOT, "served")
for d in (HOME, SERVED):
    os.makedirs(d, exist_ok=True)
os.environ["LIFTOFF_HOME"] = HOME   # before importing any liftoff module
PASS, FAIL = [], []


def ok(cond, what):
    (PASS if cond else FAIL).append(what)
    print(("  ✓ " if cond else "  ✗ ") + what, flush=True)
    return cond


def sh(cmd, cwd=None, check=True, env=None):
    r = subprocess.run(cmd, cwd=cwd, shell=isinstance(cmd, str), capture_output=True, text=True, env=env)
    if check and r.returncode != 0:
        raise SystemExit("command failed: %s\n%s%s" % (cmd, r.stdout, r.stderr))
    return r


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ------------------------------------------------------------------ the world

PORT = free_port()
server = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1", "--directory", SERVED],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
BASE = "http://127.0.0.1:%d" % PORT

fakebin = os.path.join(ROOT, "fakebin")
shutil.copytree(os.path.join(HERE, "fakebin"), fakebin)
for d in ("gh", "gl", "cb", "s3/bucket"):
    os.makedirs(os.path.join(SERVED, d), exist_ok=True)
json.dump({"gh_root": os.path.join(SERVED, "gh"), "gl_root": os.path.join(SERVED, "gl"), "cb_root": os.path.join(SERVED, "cb"),
           "s3_root": os.path.join(SERVED, "s3")},
          open(os.path.join(fakebin, "config.json"), "w"))

prefs = os.path.join(ROOT, "Alfred.alfredpreferences")
other = os.path.join(prefs, "workflows", "user.workflow.OTHER")
os.makedirs(other)
plistlib.dump({"bundleid": "com.example.other", "name": "Bookmarks", "objects": [
    {"uid": "A", "type": "alfred.workflow.input.scriptfilter", "config": {"keyword": "bm"}}]},
    open(os.path.join(other, "info.plist"), "wb"))
wf = os.path.join(prefs, "workflows", "user.workflow.LIFTOFF")
sh([sys.executable, os.path.join(REPO, "alfred", "make_workflow.py"), wf])

with open(os.path.join(HOME, "test.env"), "w") as f:
    f.write("SKIP_NOTARIZE=1\nFAKE_BIN=%s\nURL_MAP=https://sample.test/=>%s/,https://github.com/=>%s/gh/,"
            "https://gitlab.com/=>%s/gl/,https://codeberg.org/=>%s/cb/\n"
            "ALFRED_PREFS=%s\nWORKFLOW_DIR=%s\nNO_SELF_UPDATE=1\n" % (fakebin, BASE, BASE, BASE, BASE, prefs, wf))

ENV = dict(os.environ, LIFTOFF_HOME=HOME)

# The sample app: a git repo with a bare "origin".
APP = os.path.join(ROOT, "LiftoffSample")
shutil.copytree(os.path.join(HERE, "sample"), APP)
os.makedirs(os.path.join(APP, "Vendor"))
shutil.copytree(opts.sparkle, os.path.join(APP, "Vendor", "Sparkle.framework"), symlinks=True)
seed = os.urandom(32)
keyfile = os.path.join(ROOT, "keys", "sparkle-key.txt")
os.makedirs(os.path.dirname(keyfile))
open(keyfile, "w").write(base64.b64encode(seed).decode())
from liftoff import sparkle as sp  # noqa: E402
PUB = sp.public_from_private(base64.b64encode(seed).decode())
yml = open(os.path.join(APP, "project.yml")).read().replace("REPLACE_ME", PUB)
open(os.path.join(APP, "project.yml"), "w").write(yml)
sh("xcodegen generate -q", cwd=APP)
open(os.path.join(APP, ".gitignore"), "w").write("build/\n")
open(os.path.join(APP, "CHANGELOG.md"), "w").write("# Changelog\n\n<!-- new versions go below this line -->\n")
origin = os.path.join(ROOT, "remotes", "sample.git")
sh(["git", "init", "-q", "--bare", "-b", "main", origin])
for c in ("git init -q -b main", "git config user.email test@example.com", "git config user.name Test",
          "git add -A", "git commit -q -m Initial", "git remote add origin " + origin, "git push -q -u origin main"):
    sh(c, cwd=APP)


def set_feed(url):
    y = open(os.path.join(APP, "project.yml")).read()
    import re
    y = re.sub(r"SUFeedURL: .*", "SUFeedURL: " + url, y)
    open(os.path.join(APP, "project.yml"), "w").write(y)
    sh("xcodegen generate -q", cwd=APP)
    sh("git add -A && git commit -q -m 'Feed URL' && git push -q", cwd=APP)


# ------------------------------------------------------------------ driving the window

def engine(*args):
    r = subprocess.run([sys.executable, os.path.join(ENGINE, "run.py")] + list(args), capture_output=True, text=True,
                       env=ENV, timeout=900)
    if r.returncode != 0 or (r.stdout.strip() and not r.stdout.strip().startswith("{")):
        print(r.stdout[-3000:], r.stderr[-3000:])
        raise SystemExit("engine failed: %s" % (args,))
    return json.loads(r.stdout) if r.stdout.strip() else {}


def ids(out):
    return (out.get("update") or {}).get("ids") or {}


def title(out):
    return ids(out).get("pTitle", {}).get("text", "")


def note(out):
    return ids(out).get("status", {}).get("text", "")


def body(out):
    return ids(out).get("pBody", {}).get("text", "")


def buttons(out):
    i = ids(out)
    return {i[b]["text"]: b for b in ("bLeft", "b1", "b2", "b3", "bPrimary") if b in i and not i[b].get("hidden")}


def choices(out):
    i = ids(out)
    return {i["c%d" % n]["text"]: "c%d" % n for n in range(8) if "c%d" % n in i and not i.get("c%d_row" % n, {}).get("hidden")}


def fields(out):
    # Fields are in the "f" set under choices, or the "g" set when a screen has no choices (see render.py).
    i = ids(out)
    s = "f" if not i.get("formBox", {}).get("hidden", True) else "g"
    return [i.get("%s%d" % (s, n), {}).get("text", "") for n in range(5)]


def ctx(out):
    return ids(out).get("ctx", {}).get("text", "")


def press(out, label, new_fields=None, notes=""):
    b = buttons(out)
    if label not in b:
        raise SystemExit("no button %r on %r (has %s)\n%s" % (label, title(out), list(b), body(out)))
    f = list(new_fields if new_fields is not None else fields(out)) + [""] * 5
    return engine("act", ctx(out), b[label], *(f[:5] + [notes]))


def pick(out, label):
    c = choices(out)
    if label not in c:
        raise SystemExit("no choice %r on %r (has %s)" % (label, title(out), list(c)))
    return engine("act", ctx(out), c[label], *(fields(out) + [""]))


def status(pid):
    r = subprocess.run([sys.executable, os.path.join(ENGINE, "run.py"), "status", pid], capture_output=True, text=True, env=ENV)
    return json.loads(r.stdout)


def wait_job(pid, out, limit=1200):
    t = time.time()
    while ids(out).get("progress", {}).get("hidden") is False or "pulse" in out and out["pulse"].get("interval"):
        if time.time() - t > limit:
            raise SystemExit("job took too long")
        time.sleep(2)
        out = engine("pulse")
    return out


def through_checks(pid, out):
    """Clicks past warnings (Later / I Understand) until the version screen or a real problem."""
    for _ in range(12):
        t = title(out)
        b = buttons(out)
        if "I Understand" in b:
            out = press(out, "I Understand")
        elif "Later" in b and "Check Again" not in b:
            out = press(out, "Later")
        else:
            return out
    return out


def release(pid, kind_label, notes, expect_version):
    out = engine("check", "force")
    out = through_checks(pid, out)
    if title(out).endswith("is the latest"):
        out = press(out, "Release Anyway")
    ok(title(out).startswith("New ") and "Version" in str(ids(out)), "version screen for %s (%s)" % (expect_version, title(out)))
    if kind_label and choices(out):
        out = pick(out, kind_label)
    f = fields(out)
    ok(f[0] == expect_version, "suggested version %s (got %s)" % (expect_version, f[0]))
    out = press(out, "Next")
    ok(title(out) == "Release notes", "notes screen")
    out = press(out, "Next", notes=notes)
    ok(title(out) == "Ready to build", "review screen")
    out = press(out, "Build")
    out = wait_job(pid, out)
    if not title(out).startswith("Publish "):
        print(title(out), body(out), ids(out).get("log", {}).get("text", "")[-2000:])
    return out


def publish(pid, out):
    ok(title(out).startswith("Publish "), "ready to publish (%s)" % title(out))
    out = press(out, "Publish")
    out = wait_job(pid, out)
    if not title(out).endswith("is live"):
        print(title(out), body(out), ids(out).get("log", {}).get("text", "")[-2000:])
    ok(title(out).endswith("is live"), "live: %s" % title(out))
    return out


def product(pid):
    return json.load(open(os.path.join(HOME, "products", pid + ".json")))


def put_product(p):
    json.dump(p, open(os.path.join(HOME, "products", p["id"] + ".json"), "w"), indent=1)


def fetch(path):
    import urllib.request
    try:
        with urllib.request.urlopen(BASE + "/" + path, timeout=10) as r:
            return r.read().decode("utf-8", "replace")
    except Exception:
        return ""


# ------------------------------------------------------------------ 1. npr: a new product, through every screen

print("\n== New Product Release (npr) setup", flush=True)
folder = os.path.join(SERVED, "folder")
os.makedirs(folder)
set_feed("https://sample.test/folder/appcast.xml")
open(os.path.join(HOME, "current"), "w").write("new:1")
out = engine("init")
ok(title(out) == "Which app?", "npr opens the setup (%s)" % title(out))
out = press(out, "Next", [APP])
ok(title(out) == "Name and keywords", "project read: %s" % title(out))
ok(fields(out)[0] == "Build LiftoffSample", "name suggested from the project")
out = press(out, "Next", ["Build Sample", "bm, build sample", "LiftoffSample"])
ok("Keyword taken" in ids(out).get("status", {}).get("text", "") or "Bookmarks" in ids(out).get("status", {}).get("text", ""),
   "alias clash with another workflow is caught: %s" % ids(out).get("status", {}).get("text", ""))
out = press(out, "Next", ["Build Sample", "bs, build sample", "LiftoffSample"])
ok(title(out) == "Apple account", "keywords accepted")
out = pick(out, "No paid account")
out = press(out, "Next")
ok(title(out) == "Updates", "free account skips the signing screen")
out = pick(out, "In-app updates, notes in the update window")
out = press(out, "Next")
ok(title(out) == "Update key", "update key screen")
out = pick(out, "In a file")
out = press(out, "Next", ["ed25519", keyfile])
ok(title(out) == "Where do releases go?", "hosting screen")
out = pick(out, "A folder")
out = press(out, "Next")
out = press(out, "Next", [folder, "https://sample.test/folder"])
ok(title(out) == "Disk image", "packages screen (%s)" % title(out))
ok(choices(out).get("Standard design") is not None and "Customize it" in choices(out), "standard or custom disk image")
out = pick(out, "Customize it")
out = press(out, "Next")
ok(title(out) == "Disk image design", "customize leads to the design screen (%s)" % title(out))
out = pick(out, "Ruled page")
out = press(out, "Next", ["{app}", "A sample tagline", "#FBF5EA, #F3E6CF", "#6B5B45, zz", ""])
ok(title(out) == "Disk image design" and "hex" in note(out), "a bad color is caught (%s)" % note(out))
design = ["{app}", "A sample tagline", "#FBF5EA, #F3E6CF", "#6B5B45, #1F5A43", ""]
out = press(out, "Preview", design)
opened = open(os.path.join(fakebin, "open.log")).read() if os.path.exists(os.path.join(fakebin, "open.log")) else ""
ok("Preview opened" in note(out) and "_wizard-dmg/preview.png" in opened
   and os.path.exists(opened.split()[-1]), "Preview draws the window and opens it (%s)" % note(out))
out = press(out, "Back", design)
ok(title(out) == "Disk image", "back to the disk image screen")
out = pick(out, "Plain disk image")
out = press(out, "Next")
ok(title(out) == "Version numbers", "plain skips the design screen (%s)" % title(out))
out = press(out, "Next")          # versions: semver
out = press(out, "Next")          # builds: increment
ok(title(out) == "Release notes", "notes settings screen")
out = pick(out, "I'll write them")
out = press(out, "Next")
ok(title(out) == "After release", "git screen")
out = pick(out, "Commit the release's files, tag, and push")
out = press(out, "Next")
ok(title(out) == "Extras", "extras screen")
out = press(out, "Next", ["", "echo released $SHIP_VERSION > %s/after-hook.txt" % ROOT, "120"])
ok(title(out) == "Review", "review screen")
out = press(out, "Create Build Sample")
ok(title(out) == "Build Sample is ready", "product created")
pid = "liftoffsample"
info = plistlib.load(open(os.path.join(wf, "info.plist"), "rb"))
kws = sorted((o["config"].get("keyword"), o["config"].get("text")) for o in info["objects"] if o["type"].endswith("keyword"))
ok(("bs", "Build Sample") in kws and ("build sample", "Build Sample") in kws and ("{var:new_keyword}", "New Product Release") in kws,
   "Alfred keywords written: %s" % kws)

if "folder" in opts.only:
    print("\n== Folder host, free account, key file: release 1.0.1, 1.1.0, pull back", flush=True)
    out = press(out, "Check This Mac")
    out = through_checks(pid, out)
    out = release(pid, "Fix or polish", "- First line\n- Second line", "1.0.1")
    out = publish(pid, out)
    feed = fetch("folder/appcast.xml")
    ok("<sparkle:version>1</sparkle:version>" in feed and "edSignature" in feed, "appcast has build 1, signed")
    z = os.path.join(folder, "LiftoffSample-1.0.1.zip")
    sig = feed.split('sparkle:edSignature="')[1].split('"')[0] if "edSignature" in feed else ""
    v = subprocess.run([sp.tool("sign_update"), "--ed-key-file", keyfile, "--verify", z, sig], capture_output=True, text=True)
    ok(v.returncode == 0, "Sparkle verifies the zip's signature")
    ok(os.path.exists(os.path.join(folder, "LiftoffSample-1.0.1.dmg")), "disk image published")
    ok(sh("git ls-remote --tags origin v1.0.1", cwd=APP).stdout.strip() != "", "tag v1.0.1 pushed")
    ok("1.0.1" in sh("git log -1 --format=%s", cwd=APP).stdout, "release commit made")
    ok(open(os.path.join(ROOT, "after-hook.txt")).read().strip() == "released 1.0.1", "after-release command ran")
    ok("## 1.0.1" in open(os.path.join(APP, "CHANGELOG.md")).read(), "changelog entry written")
    # Make a change, then a feature release.
    open(os.path.join(APP, "Sources", "Extra.swift"), "w").write("let extra = 1\n")
    sh("git add -A && git commit -q -m 'Add the extra thing' && git push -q", cwd=APP)
    out = release(pid, "New feature", "- A new feature", "1.1.0")
    out = publish(pid, out)
    feed = fetch("folder/appcast.xml")
    ok(feed.count("<item>") == 2, "appcast keeps the earlier release (%d items)" % feed.count("<item>"))
    out = press(out, "Pull Back…")
    out = press(out, "Pull Back")
    out = wait_job(pid, out)
    feed = fetch("folder/appcast.xml")
    ok(feed.count("<item>") == 1 and "<sparkle:version>1<" in feed, "pull back removed 1.1.0 from the appcast")
    latest = json.loads(fetch("folder/latest.json") or "{}")
    ok(latest.get("version") == "1.0.1", "latest.json points at 1.0.1 again")
    st = status(pid)
    ok(st["situation"].get("case") == "started", "after pull back, a new version is needed")

if "site" in opts.only:
    print("\n== Git website host (deploys on push), 1.1.1", flush=True)
    site_bare = os.path.join(ROOT, "remotes", "site.git")
    site_served = os.path.join(SERVED, "site")
    sh(["git", "init", "-q", "--bare", "-b", "main", site_bare])
    hook = os.path.join(site_bare, "hooks", "post-receive")
    open(hook, "w").write("#!/bin/sh\nmkdir -p %s\nGIT_WORK_TREE=%s git checkout -f main\n" % (site_served, site_served))
    os.chmod(hook, 0o755)
    site = os.path.join(ROOT, "site")
    sh(["git", "clone", "-q", site_bare, site])
    os.makedirs(os.path.join(site, "apps", "sample"))
    open(os.path.join(site, "apps", "sample", "app.json"), "w").write(
        '{\n  "name": "LiftoffSample",\n  "icon": { "light": "a.png", "dark": "b.png" },\n  "version": "1.0.0",\n'
        '  "updated": "2026-01-01",\n  "download": "https://sample.test/old.dmg",\n  "tagline": "Caf\u00e9 notes"\n}\n')
    open(os.path.join(site, "apps", "sample", "changelog.md"), "w").write("# Changelog\n\n## 1.0.0 — 2026-01-01\n- First\n")
    for c in ("git config user.email test@example.com", "git config user.name Test", "git checkout -q -b main",
              "touch index.html", "git add -A", "git commit -q -m Site", "git push -q -u origin main"):
        sh(c, cwd=site)
    set_feed("https://sample.test/site/updates/sample/appcast.xml")
    p = product(pid)
    p["host"]["kind"] = "git-site"
    p["host"]["git_site"].update(repo=site, updates_dir="updates/sample", updates_url="https://sample.test/site/updates/sample",
                                 downloads_dir="download/sample", downloads_url="https://sample.test/site/download/sample")
    put_product(p)
    out = release(pid, "Fix or polish", "- Website release", "1.1.1")
    out = publish(pid, out)
    ok("<sparkle:version>" in fetch("site/updates/sample/appcast.xml"), "site serves the appcast")
    ok(fetch("site/download/sample/LiftoffSample-1.1.1.dmg") != "", "site serves the disk image")
    ok("Release LiftoffSample 1.1.1" in sh("git log -1 --format=%s", cwd=site).stdout, "site commit made")
    ok(json.loads(fetch("site/apps/sample/app.json") or "{}").get("version") == "1.0.0", "no page files set: page untouched")
    # The app's page: Settings › Website page finds the files, then the next release keeps them current.
    open(os.path.join(HOME, "current"), "w").write("edit:" + pid)
    out = engine("init")
    out = press(out, "Start from the Top")
    out = press(out, "Next", [APP])
    for _ in range(12):
        if title(out) == "Your app's page":
            break
        out = press(out, "Next")
    ok(title(out) == "Your app's page", "Settings has a Website page step for a website host (%s)" % title(out))
    out = press(out, "Next", ["apps/sample/nope.json", ""])
    ok(title(out) == "Your app's page" and "no file" in note(out), "a missing details file is caught (%s)" % note(out))
    out = press(out, "Next", ["apps/sample/app.json", "apps/sample/changelog.md"])
    for _ in range(12):
        if title(out) == "Review":
            break
        out = press(out, "Next")
    out = press(out, "Save")
    ok(product(pid)["host"]["git_site"]["page_file"] == "apps/sample/app.json", "page files saved")
    open(os.path.join(HOME, "current"), "w").write(pid)
    out = engine("check", "force")
    out = through_checks(pid, out)
    out = release(pid, "Fix or polish", "- Page follows the release", "1.1.2")
    out = publish(pid, out)
    page_text = fetch("site/apps/sample/app.json")
    page = json.loads(page_text or "{}")
    ok(page.get("version") == "1.1.2" and page.get("download") == "https://sample.test/site/download/sample/LiftoffSample-1.1.2.dmg"
       and page.get("updated") == __import__("datetime").date.today().isoformat(), "page details follow the release: %s" % page)
    ok('"icon": { "light": "a.png", "dark": "b.png" }' in page_text and "Café notes" in page_text,
       "the rest of the page keeps its formatting")
    log_text = fetch("site/apps/sample/changelog.md")
    ok(log_text.index("## 1.1.2") < log_text.index("## 1.0.0") and "- Page follows the release" in log_text,
       "page changelog gets the entry at the top")
    ok("apps/sample/app.json" in sh("git show --name-only --format= HEAD", cwd=site).stdout, "page is in the release commit")
    from liftoff import hosts as H  # noqa: E402
    H.make(product(pid)).pull_back(None, json.dumps({"version": "1.1.1", "build": "x", "date": "2026-02-02", "files": {
        "a.dmg": {"kind": "dmg", "url": "https://sample.test/site/download/sample/LiftoffSample-1.1.1.dmg"}}}),
        {"version": "1.1.2", "build": "y"}, lambda *a: None)
    page = json.loads(fetch("site/apps/sample/app.json") or "{}")
    ok(page.get("version") == "1.1.1" and page.get("download", "").endswith("1.1.1.dmg") and
       "## 1.1.2" not in fetch("site/apps/sample/changelog.md"), "pull back puts the page back: %s" % page.get("version"))

if "github" in opts.only:
    print("\n== GitHub Releases (fake gh), paid account signed by Liftoff if a Developer ID exists, 1.2.0", flush=True)
    from liftoff import build as B  # noqa: E402
    ids_ = [(sha, n) for sha, n in B.identities() if n.startswith("Developer ID Application")]
    p = product(pid)
    if ids_:
        team = ids_[0][1].rsplit("(", 1)[1].rstrip(")")
        p["account"].update(kind="paid", signing="manual", team=team)
        print("  (signing with %s, notarization skipped)" % ids_[0][1].split(":")[0], flush=True)
    p["host"]["kind"] = "github"
    p["host"]["github"].update(repo="example/sample", appcast="release")
    p["packages"]["dmg"] = "none"
    put_product(p)
    set_feed("https://github.com/example/sample/releases/latest/download/appcast.xml")
    out = release(pid, "New feature", "- GitHub release", "1.2.0")
    out = publish(pid, out)
    ok("<sparkle:version>" in fetch("gh/example/sample/releases/latest/download/appcast.xml"), "latest/download serves the appcast")
    calls = open(os.path.join(SERVED, "gh", "calls.log")).read()
    ok("release create v1.2.0" in calls and "--draft" in calls and "--draft=false" in calls,
       "release made as a draft, then published")
    ok(sh("git ls-remote --tags origin v1.2.0", cwd=APP).stdout.strip() != "", "tag pushed before the release")
    if ids_:
        zdir = tempfile.mkdtemp(dir=ROOT)
        z = os.path.join(SERVED, "gh", "example", "sample", "releases", "download", "v1.2.0", "LiftoffSample-1.2.0.zip")
        sh(["ditto", "-x", "-k", z, zdir])
        sig = subprocess.run(["codesign", "-dvv", os.path.join(zdir, "LiftoffSample.app")], capture_output=True, text=True).stderr
        ok("Authority=Developer ID Application" in sig and "runtime" in sig and "Timestamp=" in sig,
           "the released app is signed with Developer ID, hardened runtime, and a timestamp")
        sp_sig = subprocess.run(["codesign", "-dv", os.path.join(zdir, "LiftoffSample.app/Contents/Frameworks/Sparkle.framework/Versions/B/XPCServices/Downloader.xpc")],
                                capture_output=True, text=True).stderr
        ok("adhoc" not in sp_sig and "TeamIdentifier=" + team in sp_sig, "Sparkle's helpers are re-signed with Developer ID too")

if "gitlab" in opts.only:
    print("\n== GitLab Releases (fake glab), a project in a subgroup, 1.3.0", flush=True)
    p = product(pid)
    p["host"]["kind"] = "gitlab"
    p["host"]["gitlab"].update(server="https://gitlab.com", repo="example/apps/sample")
    p["packages"]["dmg"] = "none"
    put_product(p)
    set_feed("https://gitlab.com/example/apps/sample/-/releases/permalink/latest/downloads/appcast.xml")
    out = release(pid, "New feature", "- GitLab release", "1.3.0")
    out = publish(pid, out)
    gl = "gl/example/apps/sample/-/releases/"
    ok("<sparkle:version>" in fetch(gl + "permalink/latest/downloads/appcast.xml"), "permalink/latest serves the appcast")
    ok("/-/releases/v1.3.0/downloads/LiftoffSample-1.3.0.zip" in fetch(gl + "v1.3.0/downloads/appcast.xml"),
       "the appcast points at the release's own download")
    calls = open(os.path.join(SERVED, "gl", "calls.log")).read()
    ok("release create v1.3.0" in calls and "-R https://gitlab.com/example/apps/sample" in calls, "release made with glab")
    ok(sh("git ls-remote --tags origin v1.3.0", cwd=APP).stdout.strip() != "", "tag pushed before the release")
    from liftoff import hosts as H  # noqa: E402
    h = H.make(product(pid))
    ok(h.last_release()[0] == "1.3.0", "the last release is read back through glab")
    before = open(os.path.join(SERVED, "gl", "calls.log")).read()
    staged = os.path.join(SERVED, "gl", "example", "apps", "sample", "store", "v1.3.0")
    h.publish(staged, {"version": "1.3.0", "build": "x", "upload_order": sorted(os.listdir(staged)), "notes_md": ""},
              lambda *a: None)
    again = open(os.path.join(SERVED, "gl", "calls.log")).read()[len(before):]
    ok("release view" in again and "upload" not in again and "create" not in again, "publishing again sends nothing twice")
    h.pull_back(None, "", {"version": "1.3.0", "build": "x"}, lambda *a: None)
    ok(fetch(gl + "permalink/latest/downloads/appcast.xml") == "" and "release delete v1.3.0 --yes" in
       open(os.path.join(SERVED, "gl", "calls.log")).read(), "pull back deletes the release (GitLab has no drafts)")

if "forgejo" in opts.only:
    print("\n== Codeberg Releases (fake tea), with a disk image, 1.3.1", flush=True)
    p = product(pid)
    p["host"]["kind"] = "forgejo"
    p["host"]["forgejo"].update(server="https://codeberg.org", repo="example/sample")
    p["packages"]["dmg"] = "plain"
    put_product(p)
    set_feed("https://codeberg.org/example/sample/releases/download/latest/appcast.xml")
    out = release(pid, "Fix or polish", "- Codeberg release", "1.3.1")
    out = publish(pid, out)
    cb = "cb/example/sample/releases/download/"
    ok("<sparkle:version>" in fetch(cb + "latest/appcast.xml"), "releases/download/latest serves the appcast")
    ok(os.path.exists(os.path.join(SERVED, cb, "v1.3.1", "LiftoffSample-1.3.1.dmg")), "the disk image is in the release")
    calls = open(os.path.join(SERVED, "cb", "calls.log")).read()
    ok("releases create --login codeberg.org --repo example/sample --tag v1.3.1" in calls and "--draft" in calls
       and "releases edit --login codeberg.org --repo example/sample --draft false v1.3.1" in calls,
       "release made as a draft, then published")
    from liftoff import hosts as H  # noqa: E402
    h = H.make(product(pid))
    ok(h.last_release()[0] == "1.3.1", "the last release is read back through tea")
    h.pull_back(None, "", {"version": "1.3.1", "build": "x"}, lambda *a: None)
    ok(fetch(cb + "latest/appcast.xml") == "", "pull back makes it a draft, so latest no longer serves it")
    sh([os.path.join(fakebin, "tea"), "releases", "edit", "--repo", "example/sample", "--draft", "false", "v1.3.1"])

if "s3" in opts.only:
    print("\n== S3 (fake aws), downloads only, no disk image, 1.3.2", flush=True)
    p = product(pid)
    p["host"]["kind"] = "s3"
    p["host"]["s3"].update(bucket="bucket", prefix="apps/sample", public_url="https://sample.test/s3/bucket/apps/sample")
    p["updates"]["sparkle"] = False
    p["packages"]["dmg"] = "none"
    put_product(p)
    out = release(pid, "Fix or polish", "- S3 release", "1.3.2")
    out = publish(pid, out)
    latest = json.loads(fetch("s3/bucket/apps/sample/latest.json") or "{}")
    ok(latest.get("version") == "1.3.2", "latest.json on S3")
    meta = json.load(open(os.path.join(SERVED, "s3", "bucket", "apps/sample/latest.json.meta.json")))
    ok("no-cache" in meta.get("--cache-control", ""), "feed uploaded with no-cache")
    calls = open(os.path.join(SERVED, "s3", "calls.log")).read().splitlines()
    up = [c for c in calls if c.startswith("s3 cp /")]
    ok(up and "latest.json" in up[-1], "feed uploaded after the files")

if "failures" in opts.only:
    print("\n== Failures: a compile error, stopping a build, a host that doesn't serve the files yet", flush=True)
    p = product(pid)
    p["host"]["kind"] = "s3"
    p["host"]["s3"].update(bucket="bucket", prefix="apps/lag", public_url="https://sample.test/mirror/apps/lag")
    p["updates"]["sparkle"] = False
    p["packages"]["dmg"] = "none"
    p["live_timeout"] = 60
    put_product(p)
    src = os.path.join(APP, "Sources", "Extra.swift")
    good = open(src).read()
    open(src, "w").write("let extra: Int = \"not a number\"\n")
    out = release(pid, "Fix or polish", "- Lag test", "1.3.3")
    ok(title(out) == "LiftoffSample didn't build", "compile error reported: %s" % title(out))
    ok("Extra.swift" in body(out) and "error:" in body(out), "the error line is shown")
    open(src, "w").write(good)
    out = press(out, "Build Again")
    out = wait_job(pid, out)
    ok(title(out).startswith("Publish LiftoffSample 1.3.3"), "Build Again after the fix: %s" % title(out))
    out = press(out, "Publish")
    out = wait_job(pid, out, limit=300)
    ok(title(out) == "Not live yet", "a host that isn't serving the files is caught: %s" % title(out))
    ok("latest.json" in body(out) or "gives 404" in body(out), "says what's missing")
    shutil.copytree(os.path.join(SERVED, "s3", "bucket", "apps", "lag"), os.path.join(SERVED, "mirror", "apps", "lag"))
    out = press(out, "Check Again")
    out = wait_job(pid, out)
    ok(title(out).endswith("is live"), "Check Again once it's served: %s" % title(out))
    # Stopping a build part way.
    open(os.path.join(APP, "Sources", "More.swift"), "w").write("let more = 2\n")
    sh("git add -A && git commit -q -m 'More' && git push -q", cwd=APP)
    out = engine("check", "force")
    out = press(out, "Release Anyway") if "Release Anyway" in buttons(out) else out
    out = press(out, "Next")
    out = press(out, "Next", notes="- Stop test")
    out = press(out, "Build")
    time.sleep(3)
    out = press(out, "Stop")
    ok(title(out) == "Stopped", "a build can be stopped: %s" % title(out))
    out = press(out, "Continue")
    ok("1.3.4" in title(out) or title(out) in ("Release notes", "Ready to build"), "after stopping, it picks up: %s" % title(out))

if "settings" in opts.only:
    print("\n== Settings: change keywords, a second product, remove", flush=True)
    open(os.path.join(HOME, "current"), "w").write(pid)
    out = engine("check", "force")
    out = through_checks(pid, out)
    if "Settings" not in buttons(out):
        out = press(out, "Release Anyway") if "Release Anyway" in buttons(out) else out
    out = press(out, "Settings")
    ok(title(out) == "Review" and ctx(out) == "edit:" + pid, "Settings opens the review of every choice")
    out = press(out, "Start from the Top")
    out = press(out, "Next", [APP])
    ok(title(out) == "Name and keywords", "edit walks the same screens")
    out = press(out, "Next", ["Ship Sample", "ss, ship sample", "LiftoffSample"])
    for _ in range(20):
        if title(out) == "Review":
            break
        out = press(out, "Next")
    out = press(out, "Save")
    ok(title(out) == "Ship Sample is ready", "settings saved: %s" % title(out))
    info = plistlib.load(open(os.path.join(wf, "info.plist"), "rb"))
    kws = sorted(o["config"].get("keyword") for o in info["objects"] if o["type"].endswith("keyword"))
    ok("ss" in kws and "bs" not in kws, "keywords rewritten: %s" % kws)
    open(os.path.join(HOME, "current"), "w").write("new:2")
    out = engine("init")
    out = press(out, "Next", [APP])
    out = press(out, "Next", ["Another", "ss", "LiftoffSample"])
    ok("your product" in ids(out).get("status", {}).get("text", ""), "a second product can't take the first's keyword: %s"
       % ids(out).get("status", {}).get("text", ""))
    open(os.path.join(HOME, "current"), "w").write("edit:" + pid)
    out = engine("init")
    out = press(out, "Remove…")
    out = press(out, "Remove")
    info = plistlib.load(open(os.path.join(wf, "info.plist"), "rb"))
    kws = sorted(o["config"].get("keyword") for o in info["objects"] if o["type"].endswith("keyword"))
    ok(kws == ["{var:new_keyword}"] and not os.path.exists(os.path.join(HOME, "products", pid + ".json")),
       "removing the product removes its keywords: %s" % kws)

if "command" in opts.only:
    print("\n== An app built by a command (a Swift package with a build script), free account, folder", flush=True)
    TINY = os.path.join(ROOT, "Tiny")
    os.makedirs(os.path.join(TINY, "Sources", "Tiny"))
    os.makedirs(os.path.join(TINY, "Resources"))
    os.makedirs(os.path.join(TINY, "scripts"))
    open(os.path.join(TINY, "Package.swift"), "w").write(
        "// swift-tools-version:5.9\nimport PackageDescription\nlet package = Package(name: \"Tiny\", "
        "targets: [.executableTarget(name: \"Tiny\", path: \"Sources/Tiny\")])\n")
    open(os.path.join(TINY, "Sources", "Tiny", "main.swift"), "w").write('print("tiny")\n')
    plistlib.dump({"CFBundleName": "Tiny", "CFBundleExecutable": "Tiny", "CFBundleIdentifier": "com.example.tiny",
                   "CFBundlePackageType": "APPL", "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1",
                   "LSMinimumSystemVersion": "14.0"}, open(os.path.join(TINY, "Resources", "Info.plist"), "wb"))
    open(os.path.join(TINY, "scripts", "build.sh"), "w").write(
        "#!/bin/bash\nset -euo pipefail\ncd \"$(dirname \"$0\")/..\"\n"
        "BUNDLE_ID=\"${BUNDLE_ID:-com.example.tiny.dev}\"\nAPP=build/Tiny.app\nrm -rf \"$APP\"\n"
        "mkdir -p \"$APP/Contents/MacOS\"\nswiftc -O Sources/Tiny/main.swift -o \"$APP/Contents/MacOS/Tiny\"\n"
        "cp Resources/Info.plist \"$APP/Contents/Info.plist\"\n"
        "/usr/libexec/PlistBuddy -c \"Set :CFBundleIdentifier $BUNDLE_ID\" \"$APP/Contents/Info.plist\"\n"
        "codesign --force --sign - --identifier \"$BUNDLE_ID\" \"$APP\" >/dev/null 2>&1\necho Built $APP\n")
    os.chmod(os.path.join(TINY, "scripts", "build.sh"), 0o755)
    open(os.path.join(TINY, ".gitignore"), "w").write("build/\n.build/\n")
    for c in ("git init -q -b main", "git config user.email test@example.com", "git config user.name Test",
              "git add -A", "git commit -q -m Initial"):
        sh(c, cwd=TINY)
    tfolder = os.path.join(SERVED, "tiny")
    os.makedirs(tfolder)
    open(os.path.join(HOME, "current"), "w").write("new:9")
    out = engine("init")
    out = press(out, "Next", [TINY])
    ok(title(out) == "Built with a command", "a Swift package gets the build command screen (%s)" % title(out))
    f = fields(out)
    ok(f[:3] == ["scripts/build.sh", "build/Tiny.app", "Resources/Info.plist"], "command, app, and Info.plist found: %s" % f[:3])
    out = press(out, "Next", ["scripts/build.sh", "build/Tiny.app", "Resources/Nope.plist", ""])
    ok("Nope.plist" in str(ids(out).get("status", {})), "a missing Info.plist is caught")
    out = press(out, "Next", ["scripts/build.sh", "build/Tiny.app", "Resources/Info.plist", ""])
    ok(title(out) == "Name and keywords" and fields(out)[0] == "Build Tiny", "name from the Info.plist (%s)" % title(out))
    out = press(out, "Next", ["Build Tiny", "btn, build tiny", "Tiny"])
    out = pick(out, "No paid account")
    out = press(out, "Next")
    ok(title(out) == "Updates", "updates screen")
    out = press(out, "Next")       # downloads only (no Sparkle in the project)
    out = pick(out, "A folder")
    out = press(out, "Next")
    out = press(out, "Next", [tfolder, "https://sample.test/tiny"])
    out = pick(out, "No disk image")
    out = press(out, "Next")
    out = press(out, "Next")
    out = press(out, "Next")
    out = pick(out, "I'll write them")
    out = press(out, "Next")
    out = pick(out, "Leave git to me")
    out = press(out, "Next")
    out = press(out, "Next", ["", "", "120"])
    out = press(out, "Create Build Tiny")
    ok(title(out) == "Build Tiny is ready", "command product created (%s)" % title(out))
    tid = "tiny"
    ok(product(tid)["project"]["kind"] == "command" and product(tid)["account"]["signing"] == "manual",
       "saved as built by a command, signed by Liftoff")
    out = press(out, "Check This Mac")
    out = through_checks(tid, out)
    ok(title(out).startswith("New ") and fields(out)[0] == "1.0", "first release starts at the Info.plist's 1.0 (%s)" % fields(out)[:2])
    out = press(out, "Next")
    out = press(out, "Next", notes="- First Tiny release")
    out = press(out, "Build")
    out = wait_job(tid, out)
    ok("another bundle ID" in title(out), "a build with the wrong bundle ID is caught (%s)" % title(out))
    p = product(tid)
    p["project"]["command"] = "BUNDLE_ID=com.example.tiny scripts/build.sh"
    put_product(p)
    out = press(out, "Build Again") if "Build Again" in buttons(out) else engine("check", "force")
    out = wait_job(tid, out)
    if not title(out).startswith("Publish "):
        print(title(out), body(out))
    out = publish(tid, out)
    z = os.path.join(tfolder, "Tiny-1.0.zip")
    ok(os.path.exists(z), "zip published")
    zx = os.path.join(ROOT, "tinyzip")
    sh(["ditto", "-x", "-k", z, zx])
    built = plistlib.load(open(os.path.join(zx, "Tiny.app", "Contents", "Info.plist"), "rb"))
    ok(built["CFBundleIdentifier"] == "com.example.tiny" and built["CFBundleShortVersionString"] == "1.0",
       "the released app has the real bundle ID and version")
    ok(subprocess.run(["codesign", "--verify", "--strict", os.path.join(zx, "Tiny.app")]).returncode == 0,
       "the released app's signature verifies")
    # Next release: Liftoff writes the version into the Info.plist before building.
    out = release(tid, "New feature", "- Second", "1.1.0")
    # Someone commits after the build: publishing warns, and Build Again includes the commit.
    open(os.path.join(TINY, "Sources", "Tiny", "main.swift"), "w").write('print("tiny two, the second release build")\n')
    sh("git add -A && git commit -q -m 'Say tiny 2'", cwd=TINY)
    out = engine("check", "force")
    ok(title(out) == "The code changed after this build" and "Say tiny 2" in body(out),
       "a commit after the build is caught before publishing (%s)" % title(out))
    out = press(out, "Build Again")
    out = wait_job(tid, out)
    ok(title(out).startswith("Publish "), "built again (%s)" % title(out))
    out = publish(tid, out)
    zx2 = os.path.join(ROOT, "tinyzip2")
    sh(["ditto", "-x", "-k", os.path.join(tfolder, "Tiny-1.1.0.zip"), zx2])
    ok("tiny two, the second release build" in subprocess.run(["strings", os.path.join(zx2, "Tiny.app", "Contents", "MacOS", "Tiny")],
                                  capture_output=True, text=True).stdout, "the rebuilt app has the later commit")
    ok(plistlib.load(open(os.path.join(TINY, "Resources", "Info.plist"), "rb"))["CFBundleShortVersionString"] == "1.1.0",
       "the version was written to the Info.plist")

print("\n== Diagnostics", flush=True)
from liftoff import util  # noqa: E402
ok("[email]" in util.redact("me@example.com") and "~" in util.redact(os.path.expanduser("~/x")), "redaction")

server.terminate()
print("\n%d passed, %d failed" % (len(PASS), len(FAIL)))
for f in FAIL:
    print("  ✗ " + f)
if opts.keep or FAIL:
    print("Kept: " + ROOT)
else:
    shutil.rmtree(ROOT, ignore_errors=True)
sys.exit(1 if FAIL else 0)
