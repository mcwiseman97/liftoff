"""The zip for Sparkle and the disk image for downloads.

Disk image styles:
  default Liftoff's standard design: a light background with the app's name, an arrow, and "Drag … to Applications",
          with the app and an Applications shortcut laid out by Finder (needs permission to control Finder, asked once)
  styled  your own design: colors, pattern, title, tagline (drawn by dmg/background.swift), or your own picture,
          laid out the same way
  plain   the app and an Applications shortcut, no Finder layout, no permission needed
  none    no disk image
"""

import json
import os
import shutil
import tempfile
import time

from .util import Fail, run, ENGINE, expand
from . import products, build as buildmod

WINDOW = (640, 420)
APP_POS = (170, 228)
APPS_POS = (470, 228)


def make_zip(app, out):
    if os.path.exists(out):
        os.remove(out)
    r = run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", app, out], timeout=1200)
    if r.returncode != 0:
        raise Fail("Couldn't zip the app", r.stderr.strip()[-300:])


LAID_OUT = ("default", "styled")
STANDARD = {"top": "#F8F9FC", "bottom": "#E7ECF5", "text": "#4A5263", "accent": "#1F2A44", "pattern": "none",
            "tagline": ""}
PATTERNS = ["none", "ruled", "dots", "grid"]


def background_spec(p):
    """What dmg/background.swift draws for this product: the standard design, or the product's own."""
    pk = p["packages"]
    spec = dict(width=WINDOW[0], height=WINDOW[1], app=list(APP_POS), apps=list(APPS_POS), appName=p["app"],
                hint="Drag %s to Applications" % p["app"])
    if pk["dmg"] != "styled":
        spec.update(STANDARD, title=p["app"])
        return spec
    colors = pk["dmg_colors"] or [STANDARD["top"], STANDARD["bottom"]]
    text = pk["dmg_text_color"] or STANDARD["text"]
    spec.update(top=colors[0], bottom=colors[-1], text=text, accent=pk.get("dmg_accent") or text,
                title=products.fill_name(pk.get("dmg_title", "{app}"), p, ""), tagline=pk.get("dmg_tagline", ""),
                pattern=pk.get("dmg_pattern") if pk.get("dmg_pattern") in PATTERNS else "none")
    return spec


def draw_background(p, folder, preview_icon=None):
    """Draws background.png and background@2x.png (and preview.png, with the icons, when given the app's icon)."""
    spec = background_spec(p)
    if preview_icon is not None:          # "" draws a generic app icon
        spec["previewIcon"] = preview_icon
    os.makedirs(folder, exist_ok=True)
    sf = os.path.join(folder, "spec.json")
    with open(sf, "w") as f:
        json.dump(spec, f)
    r = run(["swift", os.path.join(ENGINE, "dmg", "background.swift"), folder, sf], timeout=300)
    if r.returncode != 0:
        raise Fail("Couldn't draw the disk image background", (r.stderr or r.stdout).strip()[-400:])
    return [os.path.join(folder, "background.png"), os.path.join(folder, "background@2x.png")]


def _background(p, work):
    """A 1x+2x TIFF for the window."""
    custom = expand(p["packages"]["dmg_background"]) if p["packages"]["dmg"] == "styled" else ""
    pngs = []
    if custom:
        if not os.path.exists(custom):
            raise Fail("Background picture not found", "The disk image background %s isn't there. Choose another in "
                       "Settings › Packages, or clear it to use colors." % custom, [("Settings", "settings")])
        pngs = [custom]
        two = custom[:-4] + "@2x.png" if custom.lower().endswith(".png") else ""
        if two and os.path.exists(two):
            pngs.append(two)
    else:
        pngs = draw_background(p, work)
    out = os.path.join(work, "background.tiff")
    if len(pngs) == 2:
        r = run(["tiffutil", "-cathidpicheck", pngs[0], pngs[1], "-out", out], timeout=60)
    else:
        r = run(["sips", "-s", "format", "tiff", pngs[0], "--out", out], timeout=60)
    if r.returncode != 0 or not os.path.exists(out):
        raise Fail("Couldn't prepare the background", (r.stderr or r.stdout).strip()[-300:])
    return out


FINDER = '''
on run argv
  set mountPoint to POSIX file (item 1 of argv) as alias
  set appName to item 2 of argv
  set hasBackground to (item 3 of argv) is "yes"
  tell application "Finder"
    open mountPoint
    set theWindow to container window of mountPoint
    set current view of theWindow to icon view
    set toolbar visible of theWindow to false
    set statusbar visible of theWindow to false
    set sidebar width of theWindow to 0
    set bounds of theWindow to {200, 120, %(right)d, %(bottom)d}
    set opts to icon view options of theWindow
    set arrangement of opts to not arranged
    set icon size of opts to 96
    set text size of opts to 13
    set label position of opts to bottom
    set shows item info of opts to false
    set shows icon preview of opts to false
    if hasBackground then set background picture of opts to file ".background:background.tiff" of mountPoint
    set position of item appName of mountPoint to {%(ax)d, %(ay)d}
    set position of item "Applications" of mountPoint to {%(bx)d, %(by)d}
    update mountPoint without registering applications
    delay 1
    close theWindow
  end tell
end run
''' % {"right": 200 + WINDOW[0], "bottom": 120 + WINDOW[1] + 32, "ax": APP_POS[0], "ay": APP_POS[1],
       "bx": APPS_POS[0], "by": APPS_POS[1]}


def make_dmg(p, app, out, version):
    style = p["packages"]["dmg"]
    work = tempfile.mkdtemp(prefix="liftoff-dmg-")
    mount = os.path.join(work, "mount")
    try:
        stage = os.path.join(work, "stage")
        os.makedirs(stage)
        name = os.path.basename(app)
        r = run(["ditto", app, os.path.join(stage, name)], timeout=600)
        if r.returncode != 0:
            raise Fail("Couldn't copy the app for the disk image", r.stderr.strip()[-300:])
        os.symlink("/Applications", os.path.join(stage, "Applications"))
        if style in LAID_OUT:
            os.makedirs(os.path.join(stage, ".background"))
            shutil.copy(_background(p, work), os.path.join(stage, ".background", "background.tiff"))
        volume = products.fill_name(p["packages"]["dmg_volume"] or "{app}", p, version)[:27]
        du = run(["du", "-sm", stage]).stdout.split()
        size = int(du[0]) + 30 if du else 500
        rw = os.path.join(work, "rw.dmg")
        r = run(["hdiutil", "create", "-quiet", "-volname", volume, "-srcfolder", stage, "-fs", "HFS+", "-format", "UDRW",
                 "-size", "%dm" % size, rw], timeout=900)
        if r.returncode != 0:
            raise Fail("Couldn't make the disk image", r.stderr.strip()[-300:])
        if style in LAID_OUT:
            os.makedirs(mount)
            r = run(["hdiutil", "attach", "-quiet", "-readwrite", "-noverify", "-noautoopen", "-mountpoint", mount, rw], timeout=300)
            if r.returncode != 0:
                raise Fail("Couldn't open the disk image", r.stderr.strip()[-300:])
            r = run(["osascript", "-", mount, name, "yes"], input=FINDER, timeout=120)
            if r.returncode != 0:
                msg = (r.stderr or r.stdout).strip()
                if "-1743" in msg or "Not authorized" in msg or "not allowed" in msg:
                    raise Fail("Liftoff can't control Finder yet", "Finder lays out the disk image window, and macOS hasn't "
                               "allowed that. In System Settings › Privacy & Security › Automation, turn on Finder under "
                               "Alfred, then click Build Again. (Or choose a plain disk image in Settings › Packages.)",
                               [("Open Automation Settings", "open:x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"),
                                ("Settings", "settings")])
                raise Fail("Finder couldn't lay out the disk image", msg[-400:])
            for _ in range(20):
                if os.path.exists(os.path.join(mount, ".DS_Store")):
                    break
                time.sleep(0.5)
            if not os.path.exists(os.path.join(mount, ".DS_Store")):
                raise Fail("Finder didn't save the window layout", "Try Build Again. If it keeps happening, choose a plain "
                           "disk image in Settings › Packages.")
            icns = _app_icon(app)
            if icns:
                shutil.copy(icns, os.path.join(mount, ".VolumeIcon.icns"))
                run(["xattr", "-wx", "com.apple.FinderInfo",
                     "0000000000000000040000000000000000000000000000000000000000000000", mount])
            run(["chmod", "-Rf", "go-w", mount])
            run(["sync"])
            r = run(["hdiutil", "detach", "-quiet", mount], timeout=120)
            if r.returncode != 0:
                time.sleep(2)
                run(["hdiutil", "detach", "-quiet", "-force", mount], timeout=120)
        if os.path.exists(out):
            os.remove(out)
        r = run(["hdiutil", "convert", "-quiet", rw, "-format", "ULFO", "-o", out], timeout=900)
        if r.returncode != 0:
            raise Fail("Couldn't compress the disk image", r.stderr.strip()[-300:])
        if products.paid(p):
            ident = buildmod.developer_id(p)
            r = run(["codesign", "--force", "--sign", ident, "--timestamp", out], timeout=300)
            if r.returncode != 0:
                raise Fail("Couldn't sign the disk image", r.stderr.strip()[-300:])
    finally:
        if os.path.ismount(mount):
            run(["hdiutil", "detach", "-quiet", "-force", mount], timeout=120)
        shutil.rmtree(work, ignore_errors=True)


def _app_icon(app):
    info = buildmod.app_info(app)
    name = info.get("CFBundleIconFile") or "AppIcon"
    if not name.endswith(".icns"):
        name += ".icns"
    path = os.path.join(app, "Contents/Resources", name)
    return path if os.path.exists(path) else None
