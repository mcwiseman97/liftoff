"""What a product needs on this Mac, checked live. Each check is one screen of the setup guide: what's wrong,
how to fix it, buttons to help (copy a command, open a page), and Check Again.

Commands that involve a password, an API key, or the update signing key are shown for you to run in Terminal.
Liftoff never runs, sees, or stores those.
"""

import os
import shlex

from .util import run, which, Fail, load, save, short, expand
from . import products, xcode, build as B, sparkle as sp, hosts, net, state

TERMINAL = "open:/System/Applications/Utilities/Terminal.app"


def check(cid, title, ok, message, actions=(), severity="block"):
    return {"id": cid, "title": title, "ok": bool(ok), "message": message, "actions": list(actions), "severity": severity}


def flags(p):
    return load(os.path.join(products.state_dir(p["id"]), "flags.json"))


def set_flag(p, name, value=True):
    f = flags(p)
    f[name] = value
    save(os.path.join(products.state_dir(p["id"]), "flags.json"), f)


def run_checks(p, stop_at_first=False):
    out = []

    def add(c):
        out.append(c)
        return stop_at_first and not c["ok"] and c["severity"] == "block"

    # This Mac ---------------------------------------------------------------
    if add(check("python", "Command Line Tools", True, "Python and the developer tools are installed.")):
        return out
    r = run(["xcodebuild", "-version"], timeout=120, env=xcode.xcode_env(p))
    if r.returncode != 0:
        msg = (r.stderr or r.stdout).strip()
        fix = ("Xcode isn't installed or isn't finished setting up. Install it from the App Store, open it once so it can "
               "install its components, then click Check Again.")
        actions = [("Open App Store", "open:macappstore://apps.apple.com/app/xcode/id497799835")]
        if "requires Xcode" in msg or "command line tools instance" in msg:
            fix = ("macOS is pointed at the Command Line Tools instead of Xcode. Run this in Terminal (it asks for your "
                   "Mac password):\n\n    sudo xcode-select -s /Applications/Xcode.app")
            actions = [("Copy Command", "copy:sudo xcode-select -s /Applications/Xcode.app"), ("Open Terminal", TERMINAL)]
        elif "license" in msg.lower():
            fix = "Xcode's license hasn't been accepted. Open Xcode once and accept it, or run:\n\n    sudo xcodebuild -license accept"
            actions = [("Copy Command", "copy:sudo xcodebuild -license accept"), ("Open Terminal", TERMINAL)]
        if add(check("xcode", "Xcode", False, fix, actions)):
            return out
    else:
        add(check("xcode", "Xcode", True, r.stdout.splitlines()[0] if r.stdout else "Xcode is ready."))

    if not net.online():
        if add(check("internet", "Internet connection", False, "Liftoff can't reach Apple or GitHub. Connect to the "
                     "internet, then click Check Again.")):
            return out

    # The project --------------------------------------------------------------
    try:
        products.validate(p)
        s = xcode.settings(p)
        v, b = xcode.versions(p, s)
        what = ("built by %s · %s" % (p["project"]["command"], p["project"]["app_path"]) if products.built_by_command(p)
                else "%s · scheme %s" % (p["project"]["file"], p["project"]["scheme"]))
        add(check("project", "Project", True, "%s · %s (build %s)" % (what, v, b)))
    except Fail as f:
        add(check("project", f.title, False, f.message, f.actions))
        return out

    # Signing --------------------------------------------------------------------
    team = p["account"]["team"]
    if products.paid(p):
        if not B.developer_id(p):
            ids = [n for _, n in B.identities() if n.startswith("Developer ID Application")]
            other = ("\n\nThis Mac has Developer ID certificates for other teams: %s. Check the Team ID in Settings."
                     % ", ".join(ids)) if ids else ""
            if add(check("certificate", "Developer ID certificate", False,
                         "There's no \"Developer ID Application\" certificate for team %s in your keychain.\n\n"
                         "If you're the Account Holder: Xcode › Settings › Accounts › your team › Manage Certificates › + › "
                         "Developer ID Application.\n\n"
                         "If you're on someone else's team: only the Account Holder can make one. Ask them to create it and "
                         "export it from Keychain Access as a .p12 file (with a password they tell you separately), then "
                         "double-click the .p12 to import it.%s" % (team, other),
                         [("Open Xcode", "open:/Applications/Xcode.app"),
                          ("Certificates Page", "open:https://developer.apple.com/account/resources/certificates/list"),
                          ("Settings", "settings")])):
                return out
        else:
            add(check("certificate", "Developer ID certificate", True, "Signing as team %s." % team))
        prof = p["account"]["notary_profile"] or "notary"
        r = run(["xcrun", "notarytool", "history", "--keychain-profile", prof], timeout=120)
        if r.returncode != 0:
            apple_id = 'xcrun notarytool store-credentials %s --apple-id "YOUR APPLE ACCOUNT EMAIL" --team-id %s' % (shlex.quote(prof), team)
            api_key = ("xcrun notarytool store-credentials %s --key ~/path/to/AuthKey_XXXXXXXXXX.p8 --key-id XXXXXXXXXX "
                       "--issuer YOUR-ISSUER-ID" % shlex.quote(prof))
            if add(check("notary", "Notarization login", False,
                         "There's no working notarization login named \"%s\" on this Mac. Save one in Terminal, either way:\n\n"
                         "With an app-specific password (make one at account.apple.com › Sign-In and Security):\n    %s\n\n"
                         "Or with an App Store Connect API key (Users and Access › Integrations › Team Keys):\n    %s\n\n"
                         "notarytool asks for the password itself and keeps it in your keychain; Liftoff only uses the "
                         "name \"%s\"." % (prof, apple_id, api_key, prof),
                         [("Copy (Apple Account)", "copy:" + apple_id), ("Copy (API Key)", "copy:" + api_key),
                          ("Open Terminal", TERMINAL)])):
                return out
        else:
            add(check("notary", "Notarization login", True, "notarytool can use \"%s\"." % prof))
    else:
        add(check("free", "No Developer ID", flags(p).get("free_ack", False),
                  "This product builds without a paid Apple Developer account, so the app is signed ad hoc and not "
                  "notarized. People who download it see \"Apple could not verify…\" the first time and have to open it "
                  "from System Settings › Privacy & Security › Open Anyway. Updates through Sparkle still install "
                  "normally once it's open.\n\nSay so on your download page. You can switch to a paid account any time in Settings.",
                  [("I Understand", "ack_free"), ("Settings", "settings")]))

    # Sparkle --------------------------------------------------------------------
    if products.sparkle(p):
        info = xcode.info_plist(p, s)
        if not xcode.uses_sparkle(p):
            if add(check("sparkle", "Sparkle in the app", False,
                         "%s doesn't seem to include Sparkle, which installs updates inside the app.\n\n"
                         "1. In Xcode: File › Add Package Dependencies… › https://github.com/sparkle-project/Sparkle\n"
                         "2. Add an updater (SPUStandardUpdaterController) and a Check for Updates… menu item.\n"
                         "3. Liftoff's next checks give you the Info.plist lines.\n\n"
                         "Note: copies of the app people already have can't update themselves into having Sparkle, so they "
                         "need to download this version by hand once.\n\nOr switch to downloads only in Settings."
                         % p["app"], [("Sparkle Docs", "open:https://sparkle-project.org/documentation/"),
                                      ("Settings", "settings")])):
                return out
        else:
            add(check("sparkle", "Sparkle in the app", True, "The project uses Sparkle."))
        host = hosts.make(p)
        feed = host.feed_url()
        have = info.get("SUFeedURL", "")
        if feed and have.rstrip("/") != feed.rstrip("/"):
            snippet = "<key>SUFeedURL</key>\n<string>%s</string>" % feed
            if add(check("feed", "Update address", False,
                         ("The app's Info.plist reads updates from %s, but this product publishes them at %s. " % (have, feed)
                          if have else "The app's Info.plist has no SUFeedURL, so it doesn't know where to look for updates. ")
                         + "Put this in the Info.plist (%s):\n\n%s" % (short(xcode.info_plist_path(p, s)) or "Info.plist", snippet),
                         [("Copy Lines", "copy:" + snippet), ("Settings", "settings")])):
                return out
        else:
            add(check("feed", "Update address", True, "The app reads updates from %s." % (feed or have)))

        pub = sp.public_key(p)
        app_key = info.get("SUPublicEDKey", "")
        cmds = sp.commands(p)
        if not pub:
            if app_key:
                msg = ("The app already has an update key (SUPublicEDKey), but this Mac doesn't have its private half "
                       "(%s). Don't make a new key: copies of %s people already have would reject every update signed "
                       "with it.\n\nRestore the key from your backup by running this in Terminal (with your backup's path):\n\n    %s"
                       % (sp.key_where(p), p["app"], cmds["import"]))
                if p["updates"]["key"] == "file":
                    msg = ("The key file %s is missing or isn't a Sparkle key. Put your backup there (or choose its path in "
                           "Settings). Don't make a new key: the app's SUPublicEDKey would no longer match." % short(expand(p["updates"]["key_file"])))
                if add(check("key", "Update signing key", False, msg, [("Copy Command", "copy:" + cmds["import"]),
                                                                        ("Open Terminal", TERMINAL), ("Settings", "settings")])):
                    return out
            else:
                if add(check("key", "Update signing key", False,
                             "Sparkle signs every update with a private key only you have; the app checks it with the "
                             "public half. Make the key by running this in Terminal (macOS may ask to save it to your keychain):\n\n    %s\n\n"
                             "It prints the public key. Then click Check Again." % cmds["create"],
                             [("Copy Command", "copy:" + cmds["create"]), ("Open Terminal", TERMINAL)])):
                    return out
        else:
            add(check("key", "Update signing key", True, "Found in %s." % sp.key_where(p)))
            if app_key != pub:
                snippet = "<key>SUPublicEDKey</key>\n<string>%s</string>" % pub
                msg = ("The app's Info.plist has no SUPublicEDKey. Add these lines so it can check updates:\n\n%s" % snippet
                       if not app_key else
                       "The app's SUPublicEDKey doesn't match the key on this Mac (%s). If the app has been released with "
                       "its current key, restore that key instead (see your backup); changing the app's key strands everyone "
                       "who has it. Otherwise put these lines in the Info.plist:\n\n%s" % (sp.key_where(p), snippet))
                if add(check("pubkey", "Public key in the app", False, msg, [("Copy Lines", "copy:" + snippet)])):
                    return out
            else:
                add(check("pubkey", "Public key in the app", True, "The app's SUPublicEDKey matches."))
            backed = flags(p).get("key_backup")
            kf = os.path.expanduser(p["updates"]["key_file"]) if p["updates"]["key"] == "file" else ""
            if kf:
                add(check("backup", "Key backup", backed,
                          "Your update key is the file %s. If it's lost without a copy, no copy of %s anywhere can ever "
                          "update again. Keep a copy in a password manager or on an encrypted drive (it's a secret: don't "
                          "commit it or email it), then click I've Backed It Up." % (short(kf), p["app"]),
                          [("Show File", "reveal:" + kf), ("I've Backed It Up", "ack_backup")], severity="warn"))
            else:
                add(check("backup", "Key backup", backed,
                          "If this Mac is lost without a copy of the update key, no copy of %s anywhere can ever update again. "
                          "Export it once and keep it in a password manager or an encrypted drive (it's a secret: don't commit "
                          "it or email it):\n\n    %s\n\nThen move the file somewhere safe and click I've Backed It Up. To use "
                          "the key on another Mac, import it there with:\n\n    %s" % (p["app"], cmds["export"], cmds["import"]),
                          [("Copy Command", "copy:" + cmds["export"]), ("I've Backed It Up", "ack_backup")],
                          severity="warn"))

        ent = xcode.entitlements(p, s)
        if ent.get("com.apple.security.app-sandbox"):
            bid = s.get("PRODUCT_BUNDLE_IDENTIFIER", "")
            names = [xcode.resolve(n, s) for n in ent.get("com.apple.security.temporary-exception.mach-lookup.global-name", [])]
            missing = [n for n in (bid + "-spks", bid + "-spki") if n not in names]
            launcher = str(info.get("SUEnableInstallerLauncherService", "")).lower() in ("1", "true", "yes")
            if missing or not launcher:
                ent_snip = ("<key>com.apple.security.temporary-exception.mach-lookup.global-name</key>\n<array>\n"
                            "  <string>$(PRODUCT_BUNDLE_IDENTIFIER)-spks</string>\n  <string>$(PRODUCT_BUNDLE_IDENTIFIER)-spki</string>\n</array>")
                plist_snip = "<key>SUEnableInstallerLauncherService</key>\n<true/>"
                if add(check("sandbox", "Sparkle in a sandboxed app", False,
                             "The app is sandboxed, so Sparkle needs two things to install updates:\n\n"
                             "In the Info.plist:\n%s\n\nIn the entitlements (%s):\n%s"
                             % (plist_snip, short(s.get("CODE_SIGN_ENTITLEMENTS", "")), ent_snip),
                             [("Copy Info.plist Lines", "copy:" + plist_snip), ("Copy Entitlements", "copy:" + ent_snip)])):
                    return out
            else:
                add(check("sandbox", "Sparkle in a sandboxed app", True, "The sandbox lets Sparkle install updates."))

    # Hosting --------------------------------------------------------------------
    for title, ok, message, actions in hosts.make(p).checks():
        if add(check("host-" + title.lower().replace(" ", "-"), title, ok, message, actions)):
            return out

    if p["host"]["kind"] == "git-site":
        sb = site_build_warning(p)
        if sb:
            add(check("site-build", "Website build", flags(p).get("site_build_ok", False), sb,
                      [("I've Checked", "ack_site_build")], severity="warn"))

    # Git ---------------------------------------------------------------------------
    if p["git"]["after"] != "none":
        if not state.is_repo(p):
            add(check("git", "Git", False, "The project folder isn't a git repo, so Liftoff can't commit and tag releases. "
                      "Run git init there, or choose \"leave git to me\" in Settings › After Release.",
                      [("Settings", "settings")], severity="warn"))
        elif p["git"]["after"] == "push":
            from .util import git
            remote = p["git"]["remote"] or "origin"
            ok = remote in git("remote", cwd=products.project_dir(p)).stdout.split()
            add(check("git", "Git remote", ok, "Releases are pushed to %s." % remote if ok else
                      "The project has no remote named \"%s\" to push to. Add it, change the remote in Settings, or choose "
                      "\"commit and tag only\"." % remote, [("Settings", "settings")]))

    # Optional tools -------------------------------------------------------------
    if p["notes"]["source"] == "claude":
        has = bool(which("claude"))
        add(check("claude", "Claude Code", has,
                  "Claude drafts the release notes. Drafting sends this release's commit messages and code changes to "
                  "Anthropic through Claude Code." if has else
                  "Notes are set to be drafted by Claude, but Claude Code isn't installed. Install it (claude.com/claude-code) "
                  "or choose commit messages or writing them yourself in Settings › Release Notes.",
                  [("Settings", "settings")], severity="warn"))
    if p["packages"]["dmg"] in ("default", "styled"):
        add(check("finder", "Finder access", flags(p).get("finder_ok", False),
                  "Finder lays out the disk image window, so macOS asks once to let Alfred control Finder. Click Allow "
                  "Finder Access and choose OK. (A plain disk image needs no permission: Settings › Packages.)",
                  [("Allow Finder Access", "ask_finder")], severity="warn"))
    return out


PASSTHROUGH = ("public/", "static/")       # folders Astro, Next, Vite, Hugo and others copy into the site as they are
BUILD_OUTPUTS = ("dist", "_site", "out", "build", "public")


def site_build_step(repo):
    """How the website is built, or "" when its files are served as they are."""
    pkg = load(os.path.join(repo, "package.json"))
    if (pkg.get("scripts") or {}).get("build"):
        return "npm run build"
    for name, how in (("hugo.toml", "Hugo"), ("_config.yml", "Jekyll"), (".eleventy.js", "Eleventy"),
                      ("eleventy.config.js", "Eleventy")):
        if os.path.exists(os.path.join(repo, name)):
            return how
    return ""


def site_build_warning(p):
    """A warning when the site has a build step that may not copy Liftoff's folders into the built site."""
    from urllib.parse import urlparse
    c = p["host"]["git_site"]
    repo = expand(c.get("repo", ""))
    how = site_build_step(repo) if os.path.isdir(repo) else ""
    if not how:
        return ""
    pairs = [(c.get("updates_dir", ""), c.get("updates_url", ""))]
    if c.get("downloads_dir") and p["packages"]["dmg"] != "none":
        pairs.append((c["downloads_dir"], c.get("downloads_url") or c.get("updates_url", "")))
    risky = [(d, u) for d, u in pairs if d and not d.strip("/").startswith(PASSTHROUGH)]
    if not risky:
        return ""
    where = " and ".join("%s → %s" % (d, urlparse(u).path or "/") for d, u in risky)
    msg = ("Your website has a build step (%s). Liftoff puts %s's files in %s; the build has to copy them there, or "
           "the live check after publishing fails. Some sites only copy the apps they list, so add %s's listing first."
           % (how, p["app"], where, p["app"]))
    for out in BUILD_OUTPUTS:
        built = os.path.join(repo, out)
        if os.path.isdir(built) and out + "/" not in [d.strip("/") + "/" for d, _ in risky]:
            missing = [urlparse(u).path for _, u in risky if not os.path.exists(built + urlparse(u).path.rstrip("/"))]
            if not missing:
                return ""             # the last build already serves these folders
            msg += " Its last build (%s/) has no %s yet." % (out, " or ".join(m.lstrip("/") for m in missing))
            break
    return msg


def ask_finder(p):
    r = run(["osascript", "-e", 'tell application "Finder" to get name of startup disk'], timeout=120)
    if r.returncode == 0:
        set_flag(p, "finder_ok")
        return True
    return False


def first_problem(results):
    for c in results:
        if not c["ok"] and c["severity"] == "block":
            return c
    return None
