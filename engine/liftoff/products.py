"""Products: one JSON settings file per app, in ~/Library/Application Support/Liftoff/products/<id>.json.

Every choice lives here, with a default, so each person's setup can be their own. The setup window
(wizard.py) writes these; people can also edit the file by hand (README documents every key).
"""

import copy
import os
import re

from .util import PRODUCTS_DIR, STATE_DIR, CURRENT_FILE, Fail, load, save, expand, read_text, write_text

SCHEMA = 1

DEFAULTS = {
    "schema": SCHEMA,
    "id": "",
    "name": "",                 # shown in Alfred, e.g. "Build Driftwood"
    "app": "",                  # the app's name, e.g. "Driftwood"
    "aliases": [],              # Alfred keywords that open this product, e.g. ["bd", "build driftwood"]
    "project": {
        "dir": "",              # the project folder
        "file": "",             # X.xcodeproj or X.xcworkspace, relative to dir
        "scheme": "",
        "configuration": "Release",
        "xcode": "",            # an Xcode.app to use instead of the selected one (DEVELOPER_DIR)
        "kind": "xcode",        # xcode: archive a scheme; command: a command (script, make...) builds the app
        "command": "",          # command: what builds it, run in dir (e.g. scripts/build.sh)
        "app_path": "",         # command: the .app it makes, relative to dir
        "plist": "",            # command: the Info.plist Liftoff reads and sets the version in
        "entitlements": "",     # command: optional entitlements file to sign the app with
    },
    "account": {
        "kind": "paid",         # paid: Developer ID + notarization; free: no Developer ID (ad-hoc signed)
        "team": "",             # Team ID (paid)
        "signing": "xcode",     # xcode: Xcode's Developer ID export; manual: Liftoff signs with your certificate
        "identity": "",         # manual signing: a certificate name; empty = the first "Developer ID Application" for the team
        "notary_profile": "notary",  # xcrun notarytool store-credentials <name>
    },
    "version": {
        "style": "semver",      # semver (1.4.2) | calendar (2026.12.1) | manual
        "build": "increment",   # increment | date | commits | manual
    },
    "notes": {
        "source": "claude",     # claude | commits | typed
        "changelog": "CHANGELOG.md",  # relative to the project folder; empty = no changelog file
        "heading": "## {version} — {date}",
        "guidance": "",         # extra instructions for Claude's draft (tone, audience)
    },
    "updates": {
        "sparkle": True,        # in-app updates with Sparkle 2; False = downloads only
        "key": "keychain",      # keychain | file
        "key_account": "ed25519",   # Sparkle's keychain account (generate_keys --account)
        "key_file": "",         # a private key file (generate_keys -x), e.g. on an encrypted volume
        "notes_in_app": "embed",    # embed | link | none: release notes in Sparkle's update window
        "keep": 10,             # how many releases the appcast lists
    },
    "packages": {
        "file_name": "{app}-{version}",
        "dmg": "default",       # default: the standard design | styled: your own design | plain | none
        "dmg_volume": "{app}",
        "dmg_colors": ["#F8F9FC", "#E7ECF5"],   # your own design: background gradient, top to bottom
        "dmg_text_color": "#4A5263",            # the tagline and "Drag … to Applications"
        "dmg_accent": "",                       # the title and the arrow (empty: the text color)
        "dmg_title": "{app}",
        "dmg_tagline": "",
        "dmg_pattern": "none",                  # none | ruled | dots | grid
        "dmg_background": "",   # your own 640x420 picture (PNG; a file@2x.png beside it is used too)
    },
    "host": {
        "kind": "none",         # git-site | github | gitlab | forgejo | s3 | folder | none
        "keep": 3,              # how many old versions' files stay on the host (git-site, folder)
        "git_site": {
            "repo": "",         # the website's git repo on this Mac
            "updates_dir": "",  # folder in the repo for the zip, appcast, and notes
            "updates_url": "",  # that folder's public URL
            "downloads_dir": "",    # folder for the disk image (empty = updates_dir)
            "downloads_url": "",    # its public URL (empty = updates_url)
            "page_file": "",        # the app's page details (JSON or front matter): version, date, download set each release
            "page_changelog": "",   # the page's changelog (Markdown): each release's entry goes at the top
            "message": "Release {app} {version}",
        },
        "github": {
            "repo": "",         # owner/name; empty = the project's GitHub remote
            "appcast": "release",   # release: an asset of each release | repo: a file in the project repo (GitHub Pages)
            "appcast_dir": "docs",  # repo mode: folder in the project repo
            "feed_url": "",     # repo mode: the public URL of appcast.xml
            "title": "{app} {version}",
        },
        "gitlab": {             # GitLab.com or your own GitLab, through glab
            "server": "",       # https://gitlab.com; empty = the project's git remote
            "repo": "",         # group/name (subgroups too); empty = the project's git remote
            "title": "{app} {version}",
        },
        "forgejo": {            # Codeberg, Forgejo, or Gitea, through tea
            "server": "",       # https://codeberg.org; empty = the project's git remote
            "repo": "",         # owner/name; empty = the project's git remote
            "title": "{app} {version}",
        },
        "s3": {
            "bucket": "",
            "prefix": "",       # folder in the bucket, e.g. apps/driftwood
            "endpoint": "",     # R2 and other S3-compatible storage: https://<account>.r2.cloudflarestorage.com
            "profile": "",      # aws CLI profile; empty = default
            "region": "",
            "public_url": "",   # public URL of the prefix, e.g. https://downloads.example.com/apps/driftwood
        },
        "folder": {
            "path": "",         # any folder: a synced drive, a mounted server
            "public_url": "",   # optional: its public URL, for the live check
        },
    },
    "git": {
        "after": "push",        # push: commit, tag, push | tag: commit and tag | none
        "files": "version",     # version: only the files Liftoff changed | all: everything uncommitted
        "remote": "origin",
        "tag": "v{version}",
        "message": "{app} {version}: {first_note}",   # also {notes_count}
    },
    "hooks": {
        "before_build": "",     # a shell command run in the project folder before archiving (tests, lint, xcodegen)
        "after_release": "",    # run once the release is live; SHIP_* variables describe it
    },
    "confirm_publish": True,
    "live_timeout": 600,        # seconds to wait for the host to serve the new files
}

HOST_KINDS = ["git-site", "github", "gitlab", "forgejo", "s3", "folder", "none"]


def merged(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merged(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def slug(text):
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s or "app"


def path_for(pid):
    return os.path.join(PRODUCTS_DIR, pid + ".json")


def state_dir(pid):
    d = os.path.join(STATE_DIR, pid)
    os.makedirs(d, exist_ok=True)
    return d


def all_products():
    out = []
    try:
        names = sorted(os.listdir(PRODUCTS_DIR))
    except OSError:
        return out
    for n in names:
        if n.endswith(".json"):
            p = get(n[:-5])
            if p:
                out.append(p)
    return out


def get(pid):
    if not pid or not re.fullmatch(r"[a-z0-9-]+", pid):
        return None
    raw = load(path_for(pid), None)
    if not raw:
        return None
    p = merged(DEFAULTS, raw)
    p["id"] = pid
    _upgrade_dmg(raw.get("packages") or {}, p["packages"])
    return p


OLD_DMG_COLORS = ["#1E2B4A", "#3E5F9C"]     # 1.1 and earlier: the gradient every styled disk image started with


def _upgrade_dmg(raw, pk):
    """Products saved before the standard design (no dmg_title yet): a styled disk image left in the starting colors
    becomes the standard design; one with its own colors or picture stays your own design, without a title as before."""
    if "dmg_title" in raw or raw.get("dmg") != "styled":
        return
    if not raw.get("dmg_background") and [c.upper() for c in raw.get("dmg_colors") or OLD_DMG_COLORS] == OLD_DMG_COLORS:
        pk["dmg"] = "default"
    else:
        pk["dmg_title"] = ""
        pk["dmg_text_color"] = raw.get("dmg_text_color") or "#FFFFFF"


def put(p):
    p = merged(DEFAULTS, p)
    p["schema"] = SCHEMA
    save(path_for(p["id"]), p)
    return p


def remove(pid):
    try:
        os.remove(path_for(pid))
    except OSError:
        pass


def unique_id(name):
    base = slug(name)
    pid, n = base, 2
    while os.path.exists(path_for(pid)):
        pid, n = "%s-%d" % (base, n), n + 1
    return pid


def current():
    return read_text(CURRENT_FILE).strip()


def set_current(pid):
    write_text(CURRENT_FILE, pid)


# ------------------------------------------------------------------ derived values

def project_dir(p):
    return expand(p["project"]["dir"])


def built_by_command(p):
    """True when a command (a script, make, swift build...) makes the app instead of an Xcode scheme."""
    return p["project"].get("kind") == "command"


def project_path(p):
    """The Xcode project or workspace, or for an app built by a command its Info.plist."""
    if built_by_command(p):
        return os.path.join(project_dir(p), p["project"].get("plist") or "")
    return os.path.join(project_dir(p), p["project"]["file"])


def paid(p):
    return p["account"]["kind"] == "paid"


def sparkle(p):
    return bool(p["updates"]["sparkle"])


def file_base(p, version):
    return fill_name(p["packages"]["file_name"], p, version, safe=True)


def fill_name(template, p, version, build="", safe=False, **more):
    """Fills {app} {version} {build} {date} (and any extra names). safe=True makes it a file name."""
    import datetime
    out = template or ""
    values = [("app", p["app"]), ("version", version), ("build", build), ("date", datetime.date.today().isoformat())]
    for k, v in values + list(more.items()):
        out = out.replace("{%s}" % k, str(v))
    return re.sub(r"[/:]", "-", out) if safe else out


def tag_for(p, version, build=""):
    return fill_name(p["git"]["tag"], p, version, build)


def changelog_path(p):
    rel = (p["notes"]["changelog"] or "").strip()
    return os.path.join(project_dir(p), rel) if rel else ""


def validate(p):
    """Settings that can't work, as a Fail; called before anything runs."""
    if not os.path.isdir(project_dir(p)):
        raise Fail("Project folder not found", "%s's project folder %s isn't there. Open Settings and choose it again."
                   % (p["name"], p["project"]["dir"]), [("Settings", "settings")])
    if built_by_command(p) and not os.path.isfile(project_path(p)):
        raise Fail("Info.plist not found", "%s's Info.plist (%s) isn't in %s. Open Settings to set where it is."
                   % (p["app"], p["project"].get("plist") or "not set", p["project"]["dir"]), [("Settings", "settings")])
    if not built_by_command(p) and not os.path.exists(project_path(p)):
        raise Fail("Project not found", "%s isn't in %s any more. Open Settings to choose the project again."
                   % (p["project"]["file"], p["project"]["dir"]), [("Settings", "settings")])
    if p["host"]["kind"] not in HOST_KINDS:
        raise Fail("Unknown host", "The host \"%s\" isn't one Liftoff knows. Open Settings and choose where updates go."
                   % p["host"]["kind"], [("Settings", "settings")])
    if paid(p) and not re.fullmatch(r"[A-Z0-9]{10}", p["account"]["team"] or ""):
        raise Fail("No Team ID", "Signing with Developer ID needs your 10-character Team ID (developer.apple.com › "
                   "Membership). Open Settings to add it.", [("Settings", "settings"),
                                                            ("Open Membership", "open:https://developer.apple.com/account#MembershipDetailsCard")])
