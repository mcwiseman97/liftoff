"""Reading an Xcode project: what kind of project a folder holds, its schemes, build settings, and Info.plist.

Build settings come from `xcodebuild -showBuildSettings -json`, so .pbxproj, workspaces, xcconfig files, and
Xcode 27's JSON project format all read the same way. Results are cached until a project file changes.
"""

import glob
import hashlib
import json
import os
import plistlib
import re

from .util import Fail, run, load, save, expand
from . import products

SKIP_DIRS = {".git", "build", "DerivedData", "Pods", "node_modules", ".build", "Carthage", ".swiftpm", "vendor", "Vendor"}


def xcode_env(p):
    x = (p or {}).get("project", {}).get("xcode") if p else ""
    if x:
        x = expand(x)
        dev = os.path.join(x, "Contents/Developer") if x.endswith(".app") else x
        return {"DEVELOPER_DIR": dev}
    return {}


# ------------------------------------------------------------------ what's in a folder

def detect(folder):
    """Projects and other app kinds in a folder (and one level down)."""
    folder = expand(folder)
    found = {"projects": [], "workspaces": [], "other": []}
    if not os.path.isdir(folder):
        return found
    for depth in ("*", "*/*"):
        for path in sorted(glob.glob(os.path.join(folder, depth))):
            rel = os.path.relpath(path, folder)
            if any(part in SKIP_DIRS for part in rel.split(os.sep)):
                continue
            if path.endswith(".xcworkspace") and ".xcodeproj" not in rel:
                found["workspaces"].append(rel)
            elif path.endswith(".xcodeproj"):
                found["projects"].append(rel)
        if found["projects"] or found["workspaces"]:
            break
    has = lambda name: os.path.exists(os.path.join(folder, name))
    if has("project.yml"):
        found["other"].append("xcodegen")
    if has("Project.swift") or has("Tuist"):
        found["other"].append("tuist")
    if has("Package.swift") and not found["projects"] and not found["workspaces"]:
        found["other"].append("swiftpm")
    if has("pubspec.yaml"):
        found["other"].append("flutter")
    if has("src-tauri"):
        found["other"].append("tauri")
    pkg = os.path.join(folder, "package.json")
    if os.path.exists(pkg) and "electron" in open(pkg, errors="replace").read():
        found["other"].append("electron")
    return found


OTHER_KINDS = {
    "xcodegen": ("XcodeGen", "This folder uses XcodeGen. Liftoff builds the .xcodeproj it generates: run xcodegen once, "
                 "choose the generated project, and add \"xcodegen generate\" as the before-build command (Settings › Extras) "
                 "so every release builds from project.yml."),
    "tuist": ("Tuist", "This folder uses Tuist. Liftoff builds the workspace Tuist generates: run tuist generate once and "
              "choose the generated workspace. Add \"tuist generate --no-open\" as the before-build command."),
    "swiftpm": ("a Swift package", "This folder has only a Package.swift, and swift build makes a program, not an app. "
                "Add a build script that puts the .app together (with an Info.plist), then choose \"Built with a command\", "
                "or add an Xcode app project that uses the package."),
    "flutter": ("Flutter", "Flutter apps aren't supported yet. Liftoff can release the macOS app if you choose the Xcode "
                "workspace in macos/ after running flutter build macos once, but Flutter's own build step isn't run for you."),
    "tauri": ("Tauri", "Tauri apps aren't supported yet: Tauri builds and signs the app with its own tools."),
    "electron": ("Electron", "Electron apps aren't supported yet: they're built and signed with electron-builder or "
                 "Electron Forge, not Xcode."),
}


def schemes(project_dir, project_file, p=None):
    flag = "-workspace" if project_file.endswith(".xcworkspace") else "-project"
    r = run(["xcodebuild", "-list", "-json", flag, project_file], cwd=project_dir, timeout=180, env=xcode_env(p))
    try:
        data = json.loads(r.stdout[r.stdout.index("{"):])
    except ValueError:
        raise Fail("Couldn't read the project", "xcodebuild couldn't list the schemes in %s:\n%s" %
                   (project_file, (r.stderr or r.stdout).strip()[-600:]))
    info = data.get("workspace") or data.get("project") or {}
    return info.get("schemes", [])


# ------------------------------------------------------------------ build settings

def _watched_files(p):
    if products.built_by_command(p):
        return [products.project_path(p)]
    pdir = products.project_dir(p)
    files = [products.project_path(p)]
    pf = products.project_path(p)
    if pf.endswith(".xcodeproj"):
        files += glob.glob(os.path.join(pf, "project.pbxproj")) + glob.glob(os.path.join(pf, "project.xcproj"))
    else:
        files += glob.glob(os.path.join(pf, "contents.xcworkspacedata"))
        files += glob.glob(os.path.join(pdir, "*.xcodeproj", "project.*"))
    files += version_files(pdir, "xcconfig")
    return files


def _stamp(p):
    h = hashlib.sha256()
    h.update(json.dumps([p["project"], p["account"]["kind"]], sort_keys=True).encode())
    for f in sorted(set(_watched_files(p))):
        try:
            st = os.stat(f)
            h.update(("%s %s %s" % (f, st.st_mtime_ns, st.st_size)).encode())
        except OSError:
            pass
    return h.hexdigest()


def command_settings(p):
    """Build settings for an app a command builds: what Liftoff needs, read from its Info.plist."""
    plist = products.project_path(p)
    try:
        with open(plist, "rb") as f:
            info = plistlib.load(f)
    except Exception as e:
        raise Fail("Couldn't read the Info.plist", "Liftoff reads %s's version from %s, but couldn't read it (%s). "
                   "Open Settings to set where it is." % (p["app"] or "the app", p["project"].get("plist"), e),
                   [("Settings", "settings")])
    name = info.get("CFBundleName") or info.get("CFBundleExecutable") or \
        os.path.splitext(os.path.basename(p["project"].get("app_path") or ""))[0]
    s = {"INFOPLIST_FILE": plist, "SRCROOT": products.project_dir(p), "PRODUCT_NAME": name, "_TARGET": name,
         "PRODUCT_BUNDLE_IDENTIFIER": info.get("CFBundleIdentifier", ""), "WRAPPER_EXTENSION": "app"}
    if p["project"].get("entitlements"):
        s["CODE_SIGN_ENTITLEMENTS"] = p["project"]["entitlements"]
    return s


def detect_command(folder):
    """For a folder without an Xcode project: a likely build command, the app it makes, and its Info.plist."""
    folder = expand(folder)
    out = {"command": "", "app_path": "", "plist": ""}
    for script in ("scripts/build.sh", "build.sh", "Scripts/build.sh", "tools/build.sh", "bin/build"):
        if os.path.isfile(os.path.join(folder, script)):
            out["command"] = script if "/" in script else "./" + script
            text = open(os.path.join(folder, script), errors="replace").read()
            m = re.search(r"([\w./-]*/)?([\w .-]+)\.app\b", text)
            if m:
                app = (m.group(1) or "") + m.group(2) + ".app"
                if "$" not in app:
                    out["app_path"] = app.lstrip("./") if app.startswith("./") else app
            break
    if not out["command"] and os.path.isfile(os.path.join(folder, "Makefile")):
        out["command"] = "make"
    plists = []
    for pattern in ("Info.plist", "Resources/Info.plist", "*/Info.plist", "Sources/*/Info.plist", "Support/Info.plist"):
        plists += [os.path.relpath(f, folder) for f in glob.glob(os.path.join(folder, pattern))
                   if not any(part in SKIP_DIRS for part in os.path.relpath(f, folder).split(os.sep))]
    for rel in plists:
        try:
            with open(os.path.join(folder, rel), "rb") as f:
                if plistlib.load(f).get("CFBundlePackageType", "APPL") == "APPL":
                    out["plist"] = rel
                    break
        except Exception:
            continue
    if not out["app_path"] and out["plist"]:
        try:
            with open(os.path.join(folder, out["plist"]), "rb") as f:
                name = plistlib.load(f).get("CFBundleName", "")
            out["app_path"] = "build/%s.app" % name if name else ""
        except Exception:
            pass
    return out


def settings(p, fresh=False):
    """The app target's build settings (a dict), cached until the project changes."""
    if products.built_by_command(p):
        return command_settings(p)
    cache = os.path.join(products.state_dir(p["id"]), "settings-cache.json")
    stamp = _stamp(p)
    if not fresh:
        c = load(cache)
        if c.get("stamp") == stamp and c.get("settings"):
            return c["settings"]
    pf = p["project"]["file"]
    flag = "-workspace" if pf.endswith(".xcworkspace") else "-project"
    args = ["xcodebuild", "-showBuildSettings", "-json", flag, pf, "-scheme", p["project"]["scheme"],
            "-configuration", p["project"]["configuration"] or "Release", "-destination", "generic/platform=macOS"]
    r = run(args, cwd=products.project_dir(p), timeout=240, env=xcode_env(p))
    try:
        data = json.loads(r.stdout[r.stdout.index("["):])
    except ValueError:
        msg = (r.stderr or r.stdout).strip()
        if "does not contain a scheme" in msg or "isn't configured" in msg:
            raise Fail("Scheme not found", "The project has no scheme named \"%s\". In Xcode: Product › Scheme › Manage "
                       "Schemes, tick Shared, or open Settings and choose another scheme." % p["project"]["scheme"],
                       [("Settings", "settings")])
        raise Fail("Couldn't read the build settings", "xcodebuild -showBuildSettings failed:\n%s" % msg[-700:])
    apps = [t for t in data if t.get("buildSettings", {}).get("WRAPPER_EXTENSION") == "app"
            or t.get("buildSettings", {}).get("PRODUCT_TYPE") == "com.apple.product-type.application"]
    if not apps:
        raise Fail("No app in this scheme", "The scheme \"%s\" doesn't build a Mac app. Open Settings and choose the "
                   "scheme that builds your app." % p["project"]["scheme"], [("Settings", "settings")])
    s = apps[0]["buildSettings"]
    s["_TARGET"] = apps[0].get("target", "")
    save(cache, {"stamp": stamp, "settings": s})
    return s


def forget(p):
    try:
        os.remove(os.path.join(products.state_dir(p["id"]), "settings-cache.json"))
    except OSError:
        pass


def resolve(value, s, extra=None):
    """Expands $(VAR), ${VAR}, and $(VAR:modifier) from build settings."""
    if not isinstance(value, str):
        return value
    env = dict(s)
    env.update(extra or {})

    def sub(m):
        name = m.group(1) or m.group(2)
        name = name.split(":")[0]
        return str(env.get(name, ""))
    for _ in range(4):
        new = re.sub(r"\$\(([^)]+)\)|\$\{([^}]+)\}", sub, value)
        if new == value:
            break
        value = new
    return value


def info_plist_path(p, s):
    rel = s.get("INFOPLIST_FILE", "")
    if not rel:
        return ""
    return rel if os.path.isabs(rel) else os.path.join(s.get("SRCROOT") or products.project_dir(p), rel)


def info_plist(p, s):
    """The app's Info.plist as written in the project, with build settings filled in."""
    path = info_plist_path(p, s)
    data = {}
    if path and os.path.exists(path):
        try:
            with open(path, "rb") as f:
                data = plistlib.load(f)
        except Exception:
            data = {}
    out = {k: resolve(v, s) for k, v in data.items()}
    # Generated Info.plists: INFOPLIST_KEY_* settings.
    for k, v in s.items():
        if k.startswith("INFOPLIST_KEY_"):
            out.setdefault(k[len("INFOPLIST_KEY_"):], v)
    out.setdefault("CFBundleShortVersionString", s.get("MARKETING_VERSION", ""))
    out.setdefault("CFBundleVersion", s.get("CURRENT_PROJECT_VERSION", ""))
    return out


def entitlements(p, s):
    rel = s.get("CODE_SIGN_ENTITLEMENTS", "")
    if not rel:
        return {}
    path = rel if os.path.isabs(rel) else os.path.join(s.get("SRCROOT") or products.project_dir(p), rel)
    try:
        with open(path, "rb") as f:
            return plistlib.load(f)
    except Exception:
        return {}


def versions(p, s=None):
    """(version, build) as the built app will have them."""
    s = s or settings(p)
    info = info_plist(p, s)
    return str(info.get("CFBundleShortVersionString") or ""), str(info.get("CFBundleVersion") or "")


def uses_sparkle(p):
    """Whether the project links Sparkle (Swift package, CocoaPods, Carthage, or a framework file)."""
    pdir = products.project_dir(p)
    pf = products.project_path(p)
    places = glob.glob(os.path.join(pf, "project.*")) + glob.glob(os.path.join(pdir, "*.xcodeproj", "project.*"))
    places += glob.glob(os.path.join(pdir, "**", "Package.resolved"), recursive=True)[:20]
    places += [os.path.join(pdir, n) for n in ("Podfile", "Cartfile", "project.yml", "Package.swift")]
    for f in places:
        try:
            if re.search(r"sparkle", open(f, errors="replace").read(), re.I):
                return True
        except OSError:
            pass
    return False


def version_files(folder, kind):
    """xcconfig files (or other files by extension) in the project, skipping build output and dependencies."""
    out = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        if root.count(os.sep) - folder.count(os.sep) > 4:
            dirs[:] = []
        out += [os.path.join(root, f) for f in files if f.endswith("." + kind)]
    return out
