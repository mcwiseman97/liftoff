"""Export Diagnostics: one zip with what's needed to understand a problem, safe to send to someone.

Includes Liftoff's logs (last 14 days), the product's settings, session, job, and release records, and tool
versions. Every text file is passed through util.redact: no email addresses, tokens, keys, or home folder names.
Nothing is sent anywhere; the zip is saved to the Desktop and shown in Finder.
"""

import datetime
import json
import os
import platform
import time
import zipfile

from .util import LOG_ROOT, HOME, run, redact, read_text, which
from . import VERSION, products


def tool_versions():
    out = {"liftoff": VERSION, "macos": platform.mac_ver()[0], "machine": platform.machine(),
           "python": platform.python_version()}
    for name, args in (("xcode", ["xcodebuild", "-version"]), ("xcode-select", ["xcode-select", "-p"]),
                       ("git", ["git", "--version"]), ("gh", ["gh", "--version"]), ("aws", ["aws", "--version"]),
                       ("claude", ["claude", "--version"])):
        if which(args[0]):
            r = run(args, timeout=30)
            out[name] = (r.stdout or r.stderr).strip().splitlines()[0] if (r.stdout or r.stderr).strip() else "?"
        else:
            out[name] = "not installed"
    for app in ("/Applications/Alfred 5.app", "/Applications/Alfred 6.app"):
        r = run(["defaults", "read", os.path.join(app, "Contents/Info"), "CFBundleShortVersionString"])
        if r.returncode == 0:
            out[os.path.basename(app)] = r.stdout.strip()
    return out


def export(p=None):
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H.%M")
    dest = os.path.join(HOME, "Desktop", "Liftoff Diagnostics %s.zip" % stamp)
    cutoff = time.time() - 14 * 86400
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("versions.json", json.dumps(tool_versions(), indent=1))
        for root, _, files in os.walk(LOG_ROOT):
            for f in files:
                full = os.path.join(root, f)
                if os.path.getmtime(full) >= cutoff and f.endswith((".log", ".txt")):
                    z.writestr("logs/" + os.path.relpath(full, LOG_ROOT), redact(read_text(full)[-2_000_000:]))
        targets = [p] if p else products.all_products()
        for q in targets:
            z.writestr("products/%s.json" % q["id"], redact(read_text(products.path_for(q["id"]))))
            sdir = products.state_dir(q["id"])
            for name in ("session.json", "job.json", "releases.json", "flags.json", "job.log"):
                path = os.path.join(sdir, name)
                if os.path.exists(path):
                    z.writestr("state/%s/%s" % (q["id"], name), redact(read_text(path)[-2_000_000:]))
            staged = os.path.join(sdir, "staged")
            for root, _, files in os.walk(staged):
                for f in files:
                    if f == "manifest.json":
                        z.writestr("state/%s/staged/%s/manifest.json" % (q["id"], os.path.basename(root)),
                                   redact(read_text(os.path.join(root, f))))
        z.writestr("README.txt", "Liftoff diagnostics. Email addresses, tokens, keys, and home folder names were removed.\n"
                                 "Look through it before sending it to anyone.\n")
    return dest
