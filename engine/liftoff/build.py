"""Archive, sign, verify, and notarize the app.

Paid accounts sign with Developer ID: either Xcode's Developer ID export ("xcode") or Liftoff signing every
nested piece inside out with your certificate ("manual"). Free accounts sign ad hoc. Every build then has to
pass codesign --verify --deep --strict (and, when notarized, spctl and stapler) before anything is packaged.

The work folder for a build is kept until the release is staged, so a notarization that timed out can be
picked up again without archiving twice.
"""

import json
import os
import plistlib
import re
import shutil
import time

from .util import Fail, run, TEST, load, save, log
from . import products, xcode

MACHO = {b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"}
BUNDLES = (".app", ".xpc", ".appex", ".framework", ".systemextension", ".bundle", ".plugin", ".kext", ".qlgenerator", ".mdimporter")


def work_dir(p, build):
    d = os.path.join(products.state_dir(p["id"]), "work", str(build))
    os.makedirs(d, exist_ok=True)
    return d


def progress_file(work):
    return os.path.join(work, "progress.json")


def source_stamp(p):
    """Identifies the code being built, so a retry knows whether the earlier archive is still this code."""
    from .util import git
    pdir = products.project_dir(p)
    head = git("rev-parse", "HEAD", cwd=pdir).stdout.strip()
    if not head:
        return ""
    diff = git("diff", "HEAD", "--stat", cwd=pdir).stdout + git("status", "--porcelain", cwd=pdir).stdout
    import hashlib
    return head + ":" + hashlib.sha256(diff.encode()).hexdigest()[:16]


# ------------------------------------------------------------------ identities

def identities():
    r = run(["security", "find-identity", "-v", "-p", "codesigning"], timeout=30)
    return re.findall(r'\d+\)\s+([0-9A-F]{40})\s+"([^"]+)"', r.stdout)


def developer_id(p):
    """The SHA-1 of the Developer ID Application certificate to sign with, or None."""
    want = p["account"]["identity"].strip()
    team = p["account"]["team"]
    for sha, name in identities():
        if want and (want == name or want == sha):
            return sha
        if not want and name.startswith("Developer ID Application:") and name.endswith("(%s)" % team):
            return sha
    return None


def installer_id(team):
    for sha, name in identities():
        if name.startswith("Developer ID Installer:") and name.endswith("(%s)" % team):
            return sha
    return None


# ------------------------------------------------------------------ archive and export

def _xcodebuild(p, args, logf, timeout):
    with open(logf, "a") as out:
        out.write("\n$ xcodebuild %s\n" % " ".join(args))
    r = run(["xcodebuild"] + args, cwd=products.project_dir(p), timeout=timeout, env=xcode.xcode_env(p))
    with open(logf, "a") as out:
        out.write(r.stdout[-400000:])
        out.write(r.stderr[-100000:])
    return r


def compile_errors(text, pdir):
    errs = sorted(set(re.findall(r"^(/[^\n]+?:\d+:\d+: error: [^\n]+)$", text, re.M)))
    for prefix in {pdir, os.path.realpath(pdir), pdir.replace("/private/", "/", 1), os.path.realpath(pdir).replace("/private/", "/", 1)}:
        errs = [e.replace(prefix + "/", "") for e in errs]
    if not errs:
        errs = sorted(set(re.findall(r"^(?:error|xcodebuild: error): [^\n]+$", text, re.M)))
    return errs[:5]


def archive(p, work, phase, logf):
    arch = os.path.join(work, "App.xcarchive")
    shutil.rmtree(arch, ignore_errors=True)
    pf = p["project"]["file"]
    args = ["-workspace" if pf.endswith(".xcworkspace") else "-project", pf, "-scheme", p["project"]["scheme"],
            "-configuration", p["project"]["configuration"] or "Release", "-destination", "generic/platform=macOS",
            "-archivePath", arch, "archive"]
    if products.paid(p) and p["account"]["signing"] == "xcode":
        args += ["DEVELOPMENT_TEAM=" + p["account"]["team"], "-allowProvisioningUpdates"]
    else:
        # Liftoff signs it afterwards: archive with Xcode's "Sign to Run Locally", which keeps the entitlements.
        args += ["CODE_SIGN_IDENTITY=-", "CODE_SIGN_STYLE=Manual", "DEVELOPMENT_TEAM=", "PROVISIONING_PROFILE_SPECIFIER=",
                 "PROVISIONING_PROFILE=", "CODE_SIGN_INJECT_BASE_ENTITLEMENTS=NO", "OTHER_CODE_SIGN_FLAGS=--timestamp=none"]
    phase("Archiving a Release build", 0.08)
    r = _xcodebuild(p, args, logf, timeout=3600)
    if r.returncode != 0:
        text = r.stdout + r.stderr
        errs = compile_errors(text, products.project_dir(p))
        if re.search(r"No signing certificate|requires a provisioning profile|No Account for Team|No profiles for", text):
            raise Fail("Xcode couldn't sign the archive", "Xcode needs your developer account to sign %s:\n%s\n\nIn Xcode › "
                       "Settings › Accounts, add your Apple Account (and select the team), then click Build Again. If the "
                       "app doesn't need provisioning profiles, Settings › Signing › \"Liftoff signs it\" avoids this."
                       % (p["app"], "\n".join(errs)), [("Settings", "settings")])
        raise Fail("%s didn't build" % p["app"], "The code has errors (Xcode shows the same ones with ⌘B):\n%s"
                   % ("\n".join(errs) or text.strip()[-600:]))
    apps = [os.path.join(arch, "Products/Applications", a) for a in
            sorted(os.listdir(os.path.join(arch, "Products/Applications")))] if os.path.isdir(
        os.path.join(arch, "Products/Applications")) else []
    if not apps:
        raise Fail("The archive has no app", "Xcode archived %s but the archive has no app in Products/Applications. "
                   "In the target's Build Settings, set Skip Install to No and Installation Directory to "
                   "/Applications for Release." % p["project"]["scheme"])
    return arch, apps[0]


def build_with_command(p, work, phase, logf):
    """Runs the product's build command and returns the app it made (copied into the work folder)."""
    pdir = products.project_dir(p)
    cmd = p["project"].get("command") or ""
    phase("Building with %s" % cmd, 0.08)
    with open(logf, "a") as out:
        out.write("$ %s\n" % cmd)
    r = run(["/bin/zsh", "-lc", cmd], cwd=pdir, timeout=3600)
    with open(logf, "a") as out:
        out.write(r.stdout + r.stderr)
    if r.returncode != 0:
        text = r.stdout + r.stderr
        errs = compile_errors(text, pdir)
        raise Fail("%s didn't build" % p["app"], "The build command (%s) failed:\n%s" %
                   (cmd, "\n".join(errs) or "\n".join(text.strip().splitlines()[-12:])))
    built = os.path.join(pdir, p["project"].get("app_path") or "")
    if not built.endswith(".app") or not os.path.isdir(built):
        raise Fail("The build made no app", "The build command finished, but there's no app at %s. Open Settings › "
                   "Project and set where the command puts the .app." % (p["project"].get("app_path") or "(not set)"),
                   [("Settings", "settings")])
    from . import xcode
    want = xcode.info_plist(p, xcode.settings(p))
    got = app_info(built)
    for key, what in (("CFBundleIdentifier", "bundle ID"), ("CFBundleShortVersionString", "version"),
                      ("CFBundleVersion", "build number")):
        if want.get(key) and str(got.get(key, "")) != str(want[key]):
            raise Fail("The app has another %s" % what, "%s says %s %s, but the app the command made has %s. The build "
                       "command has to put %s's Info.plist in the app as it is (or set the same values), so the release "
                       "matches. Change the command in Settings › Project, then click Build Again."
                       % (p["project"]["plist"], what, want[key], got.get(key) or "none", p["project"]["plist"]),
                       [("Settings", "settings")])
    app = os.path.join(work, "export", os.path.basename(built))
    shutil.rmtree(os.path.dirname(app), ignore_errors=True)
    os.makedirs(os.path.dirname(app))
    r = run(["ditto", built, app], timeout=600)
    if r.returncode != 0:
        raise Fail("Couldn't copy the app", r.stderr.strip()[-300:])
    return app


def export(p, arch, work, phase, logf):
    out = os.path.join(work, "export")
    shutil.rmtree(out, ignore_errors=True)
    opts = os.path.join(work, "ExportOptions.plist")
    with open(opts, "wb") as f:
        plistlib.dump({"method": "developer-id", "signingStyle": "automatic", "teamID": p["account"]["team"],
                       "destination": "export"}, f)
    phase("Exporting with your Developer ID", 0.3)
    r = _xcodebuild(p, ["-exportArchive", "-archivePath", arch, "-exportPath", out, "-exportOptionsPlist", opts,
                        "-allowProvisioningUpdates"], logf, timeout=1800)
    if r.returncode != 0:
        text = (r.stdout + r.stderr)
        lines = [l for l in text.splitlines() if "error" in l.lower()][-5:]
        raise Fail("Couldn't export with Developer ID", "Xcode's Developer ID export failed:\n%s\n\nThe certificate may be "
                   "missing or expired (Xcode › Settings › Accounts › Manage Certificates), or Xcode may need you signed "
                   "in. Then click Build Again." % "\n".join(lines))
    apps = [a for a in os.listdir(out) if a.endswith(".app")]
    if not apps:
        raise Fail("The export has no app", "Xcode's export finished without an app in it. The log has the details.")
    return os.path.join(out, apps[0])


# ------------------------------------------------------------------ signing inside out

def _is_macho(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) in MACHO
    except OSError:
        return False


def _bundle_main(path):
    """Paths of bundles' own executables (they're signed with their bundle)."""
    mains = set()
    for root, dirs, files in os.walk(path):
        for d in dirs:
            full = os.path.join(root, d)
            if not d.endswith(BUNDLES):
                continue
            if d.endswith(".framework"):
                name = d[:-len(".framework")]
                for v in os.listdir(os.path.join(full, "Versions")) if os.path.isdir(os.path.join(full, "Versions")) else []:
                    mains.add(os.path.realpath(os.path.join(full, "Versions", v, name)))
                mains.add(os.path.realpath(os.path.join(full, name)))
            else:
                info = os.path.join(full, "Contents/Info.plist")
                try:
                    exe = plistlib.load(open(info, "rb")).get("CFBundleExecutable")
                except Exception:
                    exe = None
                if exe:
                    mains.add(os.path.realpath(os.path.join(full, "Contents/MacOS", exe)))
    return mains


def nested_code(app):
    """Everything to sign before the app itself, deepest first: loose executables and libraries, then bundles."""
    mains = _bundle_main(app)
    loose, bundles = [], []
    for root, dirs, files in os.walk(os.path.join(app, "Contents")):
        for d in dirs:
            full = os.path.join(root, d)
            if d.endswith(BUNDLES) and not os.path.islink(full):
                if d.endswith(".framework"):
                    cur = os.path.join(full, "Versions/Current")
                    bundles.append(full if not os.path.isdir(cur) else full)
                else:
                    bundles.append(full)
        for f in files:
            full = os.path.join(root, f)
            if os.path.islink(full) or "/_CodeSignature/" in full:
                continue
            if os.path.realpath(full) in mains:
                continue
            if _is_macho(full):
                loose.append(full)
    depth = lambda x: x.count(os.sep)
    return sorted(set(loose), key=depth, reverse=True), sorted(set(bundles), key=depth, reverse=True)


def sign_all(p, app, phase, logf):
    paid = products.paid(p)
    ident = developer_id(p) if paid else "-"
    if paid and not ident:
        raise Fail("No Developer ID certificate", "There's no \"Developer ID Application\" certificate for team %s in your "
                   "keychain, so %s can't be signed. The setup check explains how to get one." % (p["account"]["team"], p["app"]))
    phase("Signing %s and everything inside it" % p["app"], 0.36)
    base = ["codesign", "--force", "--sign", ident, "--options", "runtime"]
    base += ["--timestamp"] if paid else ["--timestamp=none"]
    loose, bundles = nested_code(app)

    def do(args, what):
        r = run(base + args, timeout=300)
        with open(logf, "a") as out:
            out.write("$ codesign %s\n%s%s" % (" ".join(args), r.stdout, r.stderr))
        if r.returncode != 0:
            raise Fail("Couldn't sign %s" % os.path.basename(what), "codesign failed on %s:\n%s" %
                       (os.path.relpath(what, os.path.dirname(app)), (r.stderr or r.stdout).strip()[-500:]))
    for f in loose:
        do(["--preserve-metadata=entitlements,identifier", f], f)
    for b in bundles:
        do(["--preserve-metadata=entitlements,identifier", b], b)
    ent = p["project"].get("entitlements") if products.built_by_command(p) else ""
    if ent:
        do(["--entitlements", os.path.join(products.project_dir(p), ent),
            "--preserve-metadata=identifier,requirements", app], app)
    else:
        do(["--preserve-metadata=entitlements,identifier,requirements", app], app)


def needs_resign(app):
    """After Xcode's export: True if anything inside isn't signed for distribution (e.g. Sparkle's helpers ad hoc)."""
    loose, bundles = nested_code(app)
    for x in loose + bundles:
        r = run(["codesign", "-dv", x], timeout=60)
        if "Signature=adhoc" in r.stderr or "flags=0x2(adhoc)" in r.stderr or "not signed" in r.stderr:
            return True
    return False


def signature_info(path):
    r = run(["codesign", "-dvv", path], timeout=60)
    return r.stderr


def verify(p, app, logf):
    r = run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", app], timeout=300)
    with open(logf, "a") as out:
        out.write("$ codesign --verify --deep --strict\n%s%s" % (r.stdout, r.stderr))
    if r.returncode != 0:
        raise Fail("The signature doesn't check out", "codesign --verify --deep --strict found a problem:\n%s"
                   % r.stderr.strip()[-600:])
    info = signature_info(app)
    if products.paid(p):
        problems = []
        if "Authority=Developer ID Application" not in info:
            problems.append("it isn't signed with a Developer ID Application certificate")
        if "TeamIdentifier=%s" % p["account"]["team"] not in info:
            problems.append("it's signed by a team other than %s" % p["account"]["team"])
        if not re.search(r"flags=0x[0-9a-f]*\(.*runtime", info):
            problems.append("the hardened runtime is off (notarization needs it)")
        if "Timestamp=" not in info:
            problems.append("the signature has no secure timestamp")
        if problems:
            raise Fail("The app isn't signed for distribution", "Liftoff checked the signature and %s." % "; ".join(problems))


def app_entitlements(app):
    r = run(["codesign", "-d", "--entitlements", "-", "--xml", app], timeout=60)
    try:
        return plistlib.loads(r.stdout.encode()) if r.stdout.strip().startswith("<") else {}
    except Exception:
        return {}


def app_info(app):
    try:
        with open(os.path.join(app, "Contents/Info.plist"), "rb") as f:
            return plistlib.load(f)
    except Exception:
        return {}


def check_sparkle_in_app(p, app, version, build, feed_url, pub_key):
    """The built app has to be able to take updates from where this product publishes them."""
    info = app_info(app)
    if info.get("CFBundleShortVersionString") != version or str(info.get("CFBundleVersion")) != str(build):
        raise Fail("The built app has a different version", "The app says %s (build %s), but this release is %s (build %s). "
                   "Something in the build sets the version (a build phase or script). Remove it, then Build Again."
                   % (info.get("CFBundleShortVersionString"), info.get("CFBundleVersion"), version, build))
    if not products.sparkle(p):
        return
    if not os.path.isdir(os.path.join(app, "Contents/Frameworks/Sparkle.framework")):
        raise Fail("Sparkle isn't in the app", "This product sends in-app updates with Sparkle, but the built app doesn't "
                   "include Sparkle.framework. Add Sparkle to the app (see the setup check) or switch to downloads only "
                   "in Settings.", [("Settings", "settings")])
    if feed_url and info.get("SUFeedURL") and info["SUFeedURL"].rstrip("/") != feed_url.rstrip("/"):
        raise Fail("The app looks for updates somewhere else", "The app's SUFeedURL is %s, but this product publishes "
                   "its appcast at %s. Change one so they match, then Build Again." % (info["SUFeedURL"], feed_url))
    if pub_key and info.get("SUPublicEDKey") != pub_key:
        raise Fail("The app has a different update key", "The app's SUPublicEDKey doesn't match your update key, so it "
                   "would refuse this update. The setup check explains how to fix it.")
    ent = app_entitlements(app)
    if ent.get("com.apple.security.app-sandbox"):
        bid = info.get("CFBundleIdentifier", "")
        names = ent.get("com.apple.security.temporary-exception.mach-lookup.global-name") or []
        missing = [n for n in (bid + "-spks", bid + "-spki") if n not in names]
        if not info.get("SUEnableInstallerLauncherService") or missing:
            raise Fail("Sparkle can't install updates in a sandboxed app yet", "The app is sandboxed, so Sparkle needs:\n"
                       "• SUEnableInstallerLauncherService = YES in Info.plist\n"
                       "• these mach-lookup exceptions in the entitlements: %s-spks and %s-spki\n\n"
                       "The setup check shows the exact lines to add." % (bid, bid))


# ------------------------------------------------------------------ notarization

def _notary(p, args, timeout):
    return run(["xcrun", "notarytool"] + args + ["--keychain-profile", p["account"]["notary_profile"],
                                                  "--output-format", "json"], timeout=timeout)


def _json(text):
    try:
        return json.loads(text[text.index("{"):])
    except ValueError:
        return {}


def notarize(p, path, label, phase, fraction, prog, key, logf):
    """Submits `path`, waits, and staples (`stapler` needs the .app or .dmg, not the zip)."""
    if TEST.get("SKIP_NOTARIZE"):
        phase("Skipping notarization (test mode)", fraction)
        with open(logf, "a") as out:
            out.write("TEST MODE: notarization of %s skipped\n" % label)
        return
    st = load(prog)
    sub = st.get(key + "_submission")
    if not sub:
        phase("Sending %s to Apple's notary service" % label, fraction)
        upload = path
        if path.endswith(".app"):
            upload = path[:-4] + "-notarize.zip"
            r = run(["ditto", "-c", "-k", "--keepParent", path, upload], timeout=600)
            if r.returncode != 0:
                raise Fail("Couldn't zip the app for Apple", r.stderr.strip()[-300:])
        r = _notary(p, ["submit", upload, "--no-wait"], timeout=1800)
        data = _json(r.stdout)
        if r.returncode != 0 or not data.get("id"):
            msg = (r.stderr or r.stdout).strip()
            if re.search(r"profile|credential|keychain|401|Unauthorized", msg, re.I):
                raise Fail("The notarization login doesn't work", "notarytool couldn't use the saved login \"%s\":\n%s\n\n"
                           "The setup check shows how to save it again." % (p["account"]["notary_profile"], msg[-300:]))
            raise Fail("Couldn't reach Apple", "Sending %s for notarization failed (no connection, or Apple's service is "
                       "busy):\n%s\n\nNothing is lost: click Build Again." % (label, msg[-300:]))
        sub = data["id"]
        st[key + "_submission"] = sub
        save(prog, st)
        log(p["id"], "notary submission %s for %s" % (sub, label))
    phase("Apple is notarizing %s (usually 2–10 minutes)" % label, fraction + 0.02)
    r = _notary(p, ["wait", sub, "--timeout", "2h"], timeout=7500)
    data = _json(r.stdout)
    status = data.get("status", "")
    with open(logf, "a") as out:
        out.write("notarytool wait %s: %s\n%s\n" % (sub, status, r.stderr[-500:]))
    if status != "Accepted":
        if status in ("Invalid", "Rejected"):
            st.pop(key + "_submission", None)
            save(prog, st)
            lr = _notary(p, ["log", sub], timeout=300)
            issues = _json(lr.stdout).get("issues") or []
            reasons = "\n".join("• %s%s" % (i.get("message", ""), (" (%s)" % i["path"]) if i.get("path") else "")
                                for i in issues[:8])
            raise Fail("Apple rejected %s" % label, "Apple's notary service found problems:\n%s\n\nFix them, then Build Again."
                       % (reasons or lr.stdout.strip()[-600:]))
        raise Fail("Notarization isn't finished", "Apple hasn't answered yet (%s). The submission is kept: click Build Again "
                   "and Liftoff picks it up where it is, without building again." % (status or "no answer"))
    phase("Apple approved %s" % label, fraction + 0.08)
    r = run(["xcrun", "stapler", "staple", path], timeout=600)
    if r.returncode != 0:
        time.sleep(20)  # Apple's ticket can take a moment to appear
        r = run(["xcrun", "stapler", "staple", path], timeout=600)
    if r.returncode != 0:
        raise Fail("Couldn't staple the ticket", "Apple approved %s, but stapling its ticket failed:\n%s\n\nClick Build Again "
                   "in a minute." % (label, (r.stderr or r.stdout).strip()[-300:]))
    st.pop(key + "_submission", None)
    st[key + "_notarized"] = True
    save(prog, st)


def gatekeeper(p, app):
    if not products.paid(p) or TEST.get("SKIP_NOTARIZE"):
        return
    r = run(["spctl", "--assess", "--type", "execute", "-vv", app], timeout=120)
    if "source=Notarized Developer ID" not in r.stderr:
        raise Fail("Gatekeeper won't open it", "macOS's Gatekeeper check didn't accept the notarized app:\n%s" % r.stderr.strip()[-400:])
