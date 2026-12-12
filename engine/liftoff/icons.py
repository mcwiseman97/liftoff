"""Each product's own app icon, for its Alfred keywords and the window header.

Found in the project (an AppIcon asset catalog, an Icon Composer .icon, or an .icns file) and replaced by the
built app's icon after each build. Kept as products/state/<id>/icon.png; without one, Liftoff's icon shows."""
import os
import shutil
import struct

from . import products
from .util import run

SKIP_DIRS = {".git", "build", "Build", "DerivedData", "Pods", "Carthage", "node_modules", ".build", "dist",
             "SourcePackages", "Vendor"}
SIZE = 512


def path(p):
    """The product's icon.png, or "" when it has none yet."""
    f = cached(p)
    if not os.path.exists(f):
        refresh(p)
    return f if os.path.exists(f) else ""


def cached(p):
    return os.path.join(products.state_dir(p["id"]), "icon.png")


def refresh(p, app=None):
    """Updates the cached icon from a built app (preferred) or the project. Returns its path or ""."""
    out = cached(p)
    src = _app_icns(app) if app else ""
    if not src:
        src = find_in_project(products.project_dir(p))
        if src and os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(src):
            return out                       # the project's icon hasn't changed since it was cached
    if not src:
        return out if os.path.exists(out) else ""
    return out if _to_png(src, out) else (out if os.path.exists(out) else "")


def find_in_project(root):
    """The best app icon source in a project folder, or ""."""
    if not root or not os.path.isdir(root):
        return ""
    sets, composer, icns = [], [], []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.endswith((".xcodeproj", ".xcworkspace"))]
        for d in list(dirs):
            if d.endswith(".appiconset"):
                sets.append(os.path.join(dirpath, d))
                dirs.remove(d)
            elif d.endswith(".icon"):
                composer.append(os.path.join(dirpath, d))
                dirs.remove(d)
        icns += [os.path.join(dirpath, f) for f in files if f.endswith(".icns")]

    def rank(path):
        # The app's own icon first: named AppIcon, not in a widget, extension, or test target.
        low = path.lower()
        side = any(w in low for w in ("widget", "extension", "tests", "intents", "watch", "ios"))
        return (side, not os.path.basename(path).lower().startswith("appicon"), len(path))

    for group in (composer, sets, icns):
        for cand in sorted(group, key=rank):
            if cand.endswith(".appiconset"):
                best = _largest_png(cand)
                if best:
                    return best
            else:
                return cand
    return ""


def _largest_png(folder):
    best, size = "", 0
    for f in os.listdir(folder):
        if f.lower().endswith(".png"):
            w = _png_width(os.path.join(folder, f))
            if w > size:
                best, size = os.path.join(folder, f), w
    return best


def _png_width(f):
    try:
        with open(f, "rb") as fh:
            head = fh.read(24)
        return struct.unpack(">I", head[16:20])[0] if head[:8] == b"\x89PNG\r\n\x1a\n" else 0
    except OSError:
        return 0


def _app_icns(app):
    if not app or not os.path.isdir(app):
        return ""
    from . import packaging
    return packaging._app_icon(app) or ""


def _to_png(src, out):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = out + ".tmp.png"
    if src.endswith(".icon"):
        tool = _icon_composer_tool()
        if not tool:
            return False
        r = run([tool, src, "--export-image", "--output-file", tmp, "--platform", "macOS", "--rendition", "Default",
                 "--width", str(SIZE), "--height", str(SIZE), "--scale", "1"], timeout=120)
    elif src.endswith(".png") and _png_width(src) <= SIZE:
        shutil.copy(src, tmp)
        r = None
    else:
        r = run(["sips", "-s", "format", "png", "-Z", str(SIZE), src, "--out", tmp], timeout=60)
    if (r is not None and r.returncode != 0) or not os.path.exists(tmp):
        return False
    os.replace(tmp, out)
    return True


def _icon_composer_tool():
    """Icon Composer's ictool (`xcrun ictool` is a different tool that can't render .icon files)."""
    r = run(["xcode-select", "-p"], timeout=30)
    roots = [os.path.join(r.stdout.strip(), "..")] if r.returncode == 0 else []
    roots += ["/Applications/Xcode.app/Contents", "/Applications/Xcode-beta.app/Contents"]
    for root in roots:
        tool = os.path.normpath(os.path.join(root, "Applications/Icon Composer.app/Contents/Executables/ictool"))
        if os.access(tool, os.X_OK):
            return tool
    return ""
