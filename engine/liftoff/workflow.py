"""Liftoff's Alfred workflow: its info.plist (keywords and connections), and keeping product keywords in it.

Each product gets keyword objects (one per alias) titled with the product's name. A keyword runs a small script
that tells the window which product to open, then opens the window. Adding, renaming, or removing a product
rewrites info.plist; Alfred notices and reloads the workflow by itself.
"""

import glob
import os
import shutil
import re
import plistlib
import uuid

from .util import TEST, HOME, ENGINE, run, log
from . import BUNDLE_ID, NAME, VERSION

KW = "alfred.workflow.input.keyword"
SCRIPT = "alfred.workflow.action.script"
UI = "alfred.workflow.userinterface.alfredui"
EXT = "alfred.workflow.trigger.external"


def prefs_dir():
    if TEST.get("ALFRED_PREFS"):
        return TEST["ALFRED_PREFS"]
    r = run(["defaults", "read", "com.runningwithcrayons.Alfred-Preferences", "syncfolder"])
    folder = os.path.expanduser(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else \
        os.path.join(HOME, "Library/Application Support/Alfred")
    return os.path.join(folder, "Alfred.alfredpreferences")


def own_dir():
    """The installed workflow folder this engine runs from (or the test one), else None."""
    if TEST.get("WORKFLOW_DIR"):
        return TEST["WORKFLOW_DIR"]
    d = os.path.dirname(ENGINE)
    try:
        info = plistlib.load(open(os.path.join(d, "info.plist"), "rb"))
        if info.get("bundleid") == BUNDLE_ID:
            return d
    except Exception:
        pass
    return None


def _var(workflow_dir, info, name):
    """A workflow variable's value: what the person set (prefs.plist), else its default."""
    try:
        prefs = plistlib.load(open(os.path.join(workflow_dir, "prefs.plist"), "rb"))
        if prefs.get(name):
            return str(prefs[name])
    except Exception:
        pass
    for c in info.get("userconfigurationconfig") or []:
        if c.get("variable") == name:
            return str((c.get("config") or {}).get("default", ""))
    return str((info.get("variables") or {}).get(name, ""))


def keyword_of(workflow_dir, info, obj):
    k = (obj.get("config") or {}).get("keyword", "")
    if k.startswith("{var:") and k.endswith("}"):
        k = _var(workflow_dir, info, k[5:-1])
    return k.strip().lower()


def taken_keywords():
    """{keyword: workflow name} for every installed workflow except Liftoff itself."""
    out = {}
    for plist in glob.glob(os.path.join(prefs_dir(), "workflows", "*", "info.plist")):
        try:
            info = plistlib.load(open(plist, "rb"))
        except Exception:
            continue
        if info.get("disabled"):
            continue
        wd = os.path.dirname(plist)
        if info.get("bundleid") == BUNDLE_ID:
            continue  # Liftoff's own keywords: products are checked from their settings, npr separately
        for o in info.get("objects") or []:
            if "input" not in o.get("type", "") or not (o.get("config") or {}).get("keyword"):
                continue
            k = keyword_of(wd, info, o)
            if k:
                out.setdefault(k, info.get("name") or os.path.basename(wd))
    return out


def new_keyword(workflow_dir=None):
    wd = workflow_dir or own_dir()
    if not wd:
        return "npr"
    try:
        info = plistlib.load(open(os.path.join(wd, "info.plist"), "rb"))
        return _var(wd, info, "new_keyword") or "npr"
    except Exception:
        return "npr"


def clashes(aliases, product_id=None):
    """[(alias, where)] for aliases already used elsewhere."""
    from . import products
    taken = taken_keywords()
    for p in products.all_products():
        if p["id"] != product_id:
            for a in p["aliases"]:
                taken[a.lower()] = "your product \"%s\"" % p["name"]
    taken.setdefault(new_keyword(), "Liftoff's new-product keyword")
    out = []
    for a in aliases:
        if a.lower() in taken:
            out.append((a, taken[a.lower()]))
    return out


# ------------------------------------------------------------------ info.plist

def _set_current_script(target):
    # Tells the window which product (or "new:<time>") to show. Plain bash, no dependencies.
    return ('dir="$HOME/Library/Application Support/Liftoff"; mkdir -p "$dir"; '
            'printf %%s "%s" > "$dir/current"' % target.replace('"', ""))


def build_info(products_list, old=None):
    """The whole info.plist dict. Keeps object uids from `old` so Alfred's layout and settings stay put."""
    ids = {}
    for o in (old or {}).get("objects") or []:
        key = (o.get("type"), (o.get("config") or {}).get("liftoff_key") or (o.get("config") or {}).get("keyword")
               or (o.get("config") or {}).get("triggerid") or (o.get("config") or {}).get("path"))
        ids[key] = o.get("uid")

    def uid(kind, key):
        return ids.get((kind, key)) or str(uuid.uuid4()).upper()

    objects, conns, uidata = [], {}, {}
    ui_uid = uid(UI, "liftoff.alfredui")
    objects.append({"uid": ui_uid, "type": UI, "version": 1,
                    "config": {"path": "liftoff.alfredui", "launchmode": 0, "stackview": False}})
    uidata[ui_uid] = {"xpos": 560, "ypos": 40}

    def entry(key, keyword, title, subtext, target, y, product=None):
        k = uid(KW, key)
        s = uid(SCRIPT, key + ".script")
        kcfg = {"keyword": keyword, "argumenttype": 2, "withspace": False, "text": title, "subtext": subtext,
                "liftoff_key": key}
        if product:
            kcfg["liftoff_product"] = product
        objects.append({"uid": k, "type": KW, "version": 1, "config": kcfg})
        objects.append({"uid": s, "type": SCRIPT, "version": 2, "config": {
            "script": _set_current_script(target), "scriptargtype": 1, "type": 0, "concurrently": False,
            "escaping": 0, "scriptfile": "", "liftoff_key": key + ".script"}})
        conns[k] = [{"destinationuid": s, "modifiers": 0, "modifiersubtext": "", "vitoclose": False}]
        conns[s] = [{"destinationuid": ui_uid, "modifiers": 0, "modifiersubtext": "", "vitoclose": False}]
        uidata[k] = {"xpos": 40, "ypos": y}
        uidata[s] = {"xpos": 300, "ypos": y}

    entry("new", "{var:new_keyword}", "New Product Release", "Set up Liftoff for another app", "new:{now}", 40)
    y = 180
    for p in products_list:
        for i, alias in enumerate(p["aliases"]):
            entry("product:%s:%d" % (p["id"], i), alias, p["name"],
                  "Release %s: version, notes, build, publish" % p["app"], p["id"], y, product=p["id"])
            y += 130
    ext = uid(EXT, "open")
    objects.append({"uid": ext, "type": EXT, "version": 1, "config": {"availableviaurlhandler": False, "triggerid": "open"}})
    conns[ext] = [{"destinationuid": ui_uid, "modifiers": 0, "modifiersubtext": "", "vitoclose": False}]
    uidata[ext] = {"xpos": 300, "ypos": max(y, 180)}

    # "new:{now}" is filled in by the script at run time, so each npr starts a fresh setup.
    for o in objects:
        if o["type"] == SCRIPT and "new:{now}" in o["config"]["script"]:
            o["config"]["script"] = o["config"]["script"].replace('"new:{now}"', '"new:$(date +%s)"')

    return {
        "bundleid": BUNDLE_ID, "name": NAME, "createdby": "Liftoff contributors", "version": VERSION,
        "category": "Productivity", "disabled": False, "webaddress": "https://github.com/mcwiseman97/liftoff",
        "description": "Build, sign, notarize, and publish your Mac apps' updates",
        "readme": ("Type npr (New Product Release) to set up an app. You name it and choose its keywords, like "
                   "\"Build Driftwood\" with bd, and make every choice your own: Apple account, signing, Sparkle updates, "
                   "where releases go (your website, GitHub, GitLab, or Codeberg/Forgejo/Gitea Releases, S3/R2, a folder), "
                   "disk image, versions, notes, "
                   "and git.\n\nThen its keyword opens its release window: it checks this Mac, asks the version and notes, "
                   "builds, signs, notarizes, publishes, waits until it's live, and saves the code. Long steps keep going "
                   "if you close the window. If something fails, fix it and open it again: it picks up where it stopped.\n\n"
                   "Settings for each app: ~/Library/Application Support/Liftoff/products/. "
                   "More: https://github.com/mcwiseman97/liftoff"),
        "objects": objects, "connections": conns, "uidata": uidata,
        "userconfigurationconfig": [{
            "variable": "new_keyword", "type": "textfield", "label": "New product keyword",
            "description": "Starts setting up another app (New Product Release).",
            "config": {"required": True, "default": "npr", "placeholder": "npr", "trim": True}}],
        "variablesdontexport": [],
    }


def sync_keywords():
    """Writes the product keywords into the installed workflow. Returns the folder, or None if not installed."""
    from . import products
    wd = own_dir()
    if not wd:
        return None
    path = os.path.join(wd, "info.plist")
    try:
        old = plistlib.load(open(path, "rb"))
    except Exception:
        old = {}
    new = build_info(products.all_products(), old)
    # Keep what Alfred or the person added at the top level (for example a hotkey's settings).
    for k, v in old.items():
        new.setdefault(k, v)
    if old.get("objects") == new["objects"] and old.get("connections") == new["connections"]:
        sync_icons(wd)
        return wd
    # Icons first: Alfred reads a new keyword's <uid>.png when it reloads info.plist.
    sync_icons(wd, new)
    tmp = path + ".liftoff.tmp"
    with open(tmp, "wb") as f:
        plistlib.dump(new, f, fmt=plistlib.FMT_XML)
    os.replace(tmp, path)
    log(None, "rewrote workflow keywords (%d products)" % len(products.all_products()))
    return wd


UID_PNG = re.compile(r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}\.png$")


def sync_icons(wd=None, info=None):
    """Gives each product's keywords its app's icon (Alfred shows <object uid>.png for an object) and removes
    icons of keywords that are gone. Cheap when nothing changed."""
    from . import products, icons
    wd = wd or own_dir()
    if not wd:
        return
    if info is None:
        try:
            info = plistlib.load(open(os.path.join(wd, "info.plist"), "rb"))
        except Exception:
            return
    by_id = {p["id"]: p for p in products.all_products()}
    want = {}
    for o in info.get("objects") or []:
        pid = (o.get("config") or {}).get("liftoff_product")
        if o.get("type") == KW and pid in by_id:
            src = icons.path(by_id[pid])
            if src:
                want[o["uid"] + ".png"] = src
    for name, src in want.items():
        dst = os.path.join(wd, name)
        if not os.path.exists(dst) or os.path.getsize(dst) != os.path.getsize(src) \
                or os.path.getmtime(dst) < os.path.getmtime(src):
            shutil.copy2(src, dst)
    for name in os.listdir(wd):
        if UID_PNG.match(name) and name not in want:
            os.remove(os.path.join(wd, name))


def keywords_match():
    """False when the installed workflow's keywords differ from the products' (e.g. right after updating Liftoff,
    or after a product's settings file was deleted by hand)."""
    from . import products
    wd = own_dir()
    if not wd:
        return True
    try:
        info = plistlib.load(open(os.path.join(wd, "info.plist"), "rb"))
    except Exception:
        return False
    have = {(o.get("config") or {}).get("keyword") for o in info.get("objects") or [] if o.get("type") == KW}
    want = {a for p in products.all_products() for a in p["aliases"]} | {"{var:new_keyword}"}
    return have == want
