"""Liftoff updates itself from its GitHub Releases: once a day it looks for a newer release with a
.alfredworkflow file. Installing only happens when the person clicks the header's update button: Liftoff
downloads the workflow file and opens it, and Alfred asks before replacing the installed one. Product settings
live outside the workflow, so they survive; the keywords are written back on the next open.
"""

import json
import os
import time

from .util import load, save, STATE_DIR, vtuple, run, log, TEST
from . import VERSION, REPO, net

CACHE = os.path.join(STATE_DIR, "_selfupdate.json")
DAY = 86400


def available():
    """{"version", "url"} when a newer Liftoff is out (from the daily check's cache; never waits on the network)."""
    c = load(CACHE)
    if TEST.get("NO_SELF_UPDATE"):
        return None
    if time.time() - c.get("checked", 0) > DAY and not c.get("checking"):
        _check_in_background()
    if c.get("version") and vtuple(c["version"]) > vtuple(VERSION) and c.get("url"):
        return c
    return None


def _check_in_background():
    import subprocess
    import sys
    from .util import ENGINE, ENV, ROOT
    c = load(CACHE)
    c["checking"] = time.time()
    save(CACHE, c)
    subprocess.Popen([sys.executable, os.path.join(ENGINE, "run.py"), "selfcheck"], cwd=ROOT, env=ENV,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def check_now():
    st, body = net.fetch("https://api.github.com/repos/%s/releases/latest" % REPO, timeout=20, nocache=False)
    c = {"checked": time.time()}
    if st == 200:
        try:
            rel = json.loads(body)
            tag = (rel.get("tag_name") or "").lstrip("v")
            asset = next((a for a in rel.get("assets") or [] if a.get("name", "").endswith(".alfredworkflow")), None)
            if tag and asset:
                c.update(version=tag, url=asset.get("browser_download_url"), notes=rel.get("body", "")[:2000])
        except ValueError:
            pass
    save(CACHE, c)


def install():
    c = available()
    if not c:
        return {"update": {"ids": {"status": {"text": "Liftoff is up to date.", "colour": "secondaryLabelColor"}}}}
    dest_dir = os.path.join(STATE_DIR, "_updates")
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, "Liftoff-%s.alfredworkflow" % c["version"])
    st, body = net.fetch(c["url"], timeout=120, nocache=False)
    if st != 200 or len(body) < 1000:
        return {"update": {"ids": {"status": {"text": "Couldn't download Liftoff %s (%s). Try again later." % (c["version"], st),
                                              "colour": "systemRedColor"}}}}
    with open(dest, "wb") as f:
        f.write(body)
    log(None, "downloaded Liftoff %s" % c["version"])
    run(["open", dest])
    return {"finish": {}}
