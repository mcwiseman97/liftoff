"""New Product Release (npr) and a product's Settings: one question per screen, every answer the person's own.

The draft lives in state/_wizard.json until it's saved as products/<id>.json. Each step has a screen and an
apply() that reads the typed fields; choices are clicked (c0..c7) and saved straight into the draft.
"""

import copy
import os
import re
import shutil

from .util import Fail, STATE_DIR, load, save, expand, short, log, TEST, run, which
from . import products, xcode, workflow, hosts, selfupdate, render, sitepage

DRAFT = os.path.join(STATE_DIR, "_wizard.json")

STEPS = [("project", "Project"), ("name", "Name and keywords"), ("account", "Apple account"), ("signing", "Signing"),
         ("updates", "Updates"), ("key", "Update key"), ("host", "Hosting"), ("host2", "Hosting details"),
         ("site_page", "Website page"), ("packages", "Disk image"), ("dmg_design", "Disk image design"), ("versions", "Version numbers"), ("builds", "Build numbers"),
         ("notes", "Release notes"), ("git", "After release"), ("extras", "Extras"), ("review", "Review")]


def applies(step, d):
    p = d["p"]
    if step == "signing":
        return p["account"]["kind"] == "paid"
    if step == "key":
        return bool(p["updates"]["sparkle"])
    if step == "host2":
        return p["host"]["kind"] != "none"
    if step == "dmg_design":
        return p["packages"]["dmg"] == "styled"
    if step == "site_page":
        return p["host"]["kind"] == "git-site"
    return True


def visible_steps(d):
    return [(k, t) for k, t in STEPS if applies(k, d)]


# ------------------------------------------------------------------ the draft

def draft():
    return load(DRAFT)


def put(d):
    save(DRAFT, d)
    return d


def start_new(token):
    d = draft()
    if d.get("token") == token and d.get("mode") == "new":
        return d
    d = {"mode": "new", "token": token, "step": "project", "p": copy.deepcopy(products.DEFAULTS), "detected": {}}
    return put(d)


def start_edit(p):
    d = {"mode": "edit", "token": "edit:" + p["id"], "step": "review", "p": copy.deepcopy(p), "detected": {},
         "base": copy.deepcopy(p)}
    put(d)
    products.set_current("edit:" + p["id"])
    return show(d)


def ctx_of(d):
    return d.get("token", "new")


def resumable(d, ctx):
    """The draft belongs to this window, and for Settings, the product hasn't changed on disk since it began
    (Edit Settings File, an update's migration), so Save never undoes those changes."""
    if not d or ctx_of(d) != ctx:
        return False
    if ctx.startswith("edit:"):
        return d.get("base") == products.get(ctx[5:])
    return True


# ------------------------------------------------------------------ screens

def wizard_icon(d):
    """The app's icon once its project is known (a new setup has no saved icon yet, so it is read from the project)."""
    from . import icons
    p = d["p"]
    if d["mode"] == "edit":
        return icons.path(p)
    try:
        src = icons.find_in_project(products.project_dir(p)) if p["project"].get("dir") else ""
    except Exception:
        return ""
    return src if src.endswith(".png") else ""


def base(d, **kw):
    steps = []
    vis = visible_steps(d)
    keys = [k for k, _ in vis]
    cur = keys.index(d["step"]) if d["step"] in keys else 0
    for i, (k, t) in enumerate(vis):
        meta = summary(d, k) if i < cur or d["mode"] == "edit" else ""
        steps.append({"title": t, "state": "now" if i == cur else ("done" if i < cur or d["mode"] == "edit" else "todo"),
                      "meta": meta})
    p = d["p"]
    header = ("Settings · " + p["name"]) if d["mode"] == "edit" else "New Product Release"
    upd = selfupdate.available()
    sc = {"ctx": ctx_of(d), "header": header, "test": bool(TEST), "appicon": wizard_icon(d),
          "sub": ("TEST MODE · " if TEST else "") + ("Every choice here is yours, and you can change it later in Settings."
                                                     if d["mode"] == "new" else short(products.path_for(p["id"]))),
          "update": ("Liftoff %s available" % upd["version"]) if upd else "", "steps": steps}
    buttons = kw.pop("buttons", {})
    sc.update(kw)
    labels, acts = {}, {}
    for slot, (label, action) in buttons.items():
        labels[slot] = label
        acts[slot] = action
    if upd:
        acts["hUpdate"] = "update_self"
    sc["buttons"] = labels
    d["buttons"] = acts
    d["choice_values"] = [c.get("value") for c in kw.get("choices") or []]
    put(d)
    return sc


def nav(d, primary="Next"):
    b = {"bPrimary": (primary, "next")}
    if d["step"] != "project":
        b["bLeft"] = ("Back", "back")
    if d["mode"] == "new" and d["step"] not in ("project", "name", "review") and d["p"]["aliases"]:
        b["b3"] = ("Use Defaults for the Rest", "to_review")
    return b


def choice(title, detail, value, current):
    return {"title": title, "detail": detail, "value": value, "selected": value == current}


def summary(d, step):
    p = d["p"]
    if step == "project":
        if products.built_by_command(p):
            return "%s, built by a command" % os.path.basename(p["project"]["app_path"])
        return "%s · %s" % (p["project"]["file"], p["project"]["scheme"]) if p["project"]["file"] else ""
    if step == "name":
        return "%s · %s" % (p["name"], ", ".join(p["aliases"]))
    if step == "account":
        return {"paid": "Paid (Developer ID)", "free": "Free (no Developer ID)"}.get(p["account"]["kind"], "")
    if step == "signing":
        return ("Xcode's export" if p["account"]["signing"] == "xcode" else "Liftoff signs") + " · " + p["account"]["team"]
    if step == "updates":
        return ("Sparkle, notes " + p["updates"]["notes_in_app"]) if p["updates"]["sparkle"] else "Downloads only"
    if step == "key":
        return ("Keychain: " + p["updates"]["key_account"]) if p["updates"]["key"] == "keychain" else "File: " + short(p["updates"]["key_file"])
    if step == "host":
        return {"git-site": "Website (git)", "github": "GitHub Releases", "gitlab": "GitLab Releases",
                "forgejo": "Codeberg/Forgejo/Gitea Releases", "s3": "S3 / R2", "folder": "A folder",
                "none": "Build only"}.get(p["host"]["kind"], "")
    if step == "host2":
        return hosts.make(p).describe()
    if step == "site_page":
        files = [os.path.basename(f) for f in hosts.make(p).page_files()]
        return " and ".join(files) if files else "Not updated"
    if step == "packages":
        return {"default": "Standard design", "styled": "Your own design", "plain": "Plain disk image",
                "none": "Zip only"}.get(p["packages"]["dmg"], "")
    if step == "dmg_design":
        pk = p["packages"]
        if pk["dmg_background"]:
            return "Picture: " + os.path.basename(pk["dmg_background"])
        return "%s, %s" % ({"none": "Plain", "ruled": "Ruled page", "dots": "Dots", "grid": "Grid"}.get(pk["dmg_pattern"], "Plain"),
                           " to ".join(pk["dmg_colors"]))
    if step == "versions":
        return {"semver": "Semantic (1.2.3)", "calendar": "Calendar (2026.12.1)",
                "manual": "You type it"}[p["version"]["style"]]
    if step == "builds":
        return {"increment": "+1", "date": "Date", "commits": "Commit count", "manual": "You type it"}[p["version"]["build"]]
    if step == "notes":
        return {"claude": "Claude drafts", "commits": "From commits", "typed": "You write them"}[p["notes"]["source"]]
    if step == "git":
        return {"push": "Commit, tag, push", "tag": "Commit and tag", "none": "Leave git to me"}[p["git"]["after"]]
    if step == "extras":
        return "Ask before publishing" if p["confirm_publish"] else "Publish when built"
    return ""


def show(d, note="", tone="red"):
    step = d["step"]
    fn = globals()["screen_" + step]
    sc = fn(d)
    if note:
        sc["status"], sc["status_tone"] = note, tone
    return sc


def screen_project(d):
    p, det = d["p"], d["detected"]
    pick = d.get("pick")
    if pick == "project":
        found = det.get("found", {})
        options = found.get("workspaces", []) + found.get("projects", [])
        return base(d, icon="folder.fill", title="Which project?",
                    body="This folder has more than one. Choose the one that builds your app (a workspace if you use CocoaPods).",
                    choices=[choice(o, "Workspace" if o.endswith(".xcworkspace") else "Project", o, p["project"]["file"])
                             for o in options[:render.N_CHOICES]], buttons=nav(d))
    if pick == "scheme":
        sch = det.get("schemes", [])
        return base(d, icon="folder.fill", title="Which scheme builds the app?",
                    body="%s has these shared schemes. Pick the one you archive for release.%s"
                         % (p["project"]["file"], "" if len(sch) <= 8 else " (More than 8: type its name below.)"),
                    choices=[choice(s, "", s, p["project"]["scheme"]) for s in sch[:render.N_CHOICES]],
                    fields=[{"label": "Scheme", "value": p["project"]["scheme"], "placeholder": sch[0] if sch else ""}]
                    if len(sch) > 8 else [], buttons=nav(d))
    if pick == "command":
        pr = p["project"]
        return base(d, icon="terminal.fill", title="Built with a command",
                    body="There's no Xcode project here, so Liftoff runs your build command in %s instead. Before each "
                         "build it sets the version in the Info.plist; after it, it signs the app it made (Developer ID "
                         "and hardened runtime, inside out), notarizes, and packages it. Make the command build for release "
                         "with the app's real bundle ID." % short(expand(pr["dir"])),
                    fields=[{"label": "Build command", "value": pr["command"], "placeholder": "scripts/build.sh"},
                            {"label": "App it makes", "value": pr["app_path"], "placeholder": "build/MyApp.app"},
                            {"label": "Info.plist", "value": pr["plist"], "placeholder": "Resources/Info.plist"},
                            {"label": "Entitlements (optional)", "value": pr["entitlements"],
                             "placeholder": "MyApp.entitlements"}],
                    buttons=nav(d))
    body = ("Liftoff releases one app per product. Choose the folder with its Xcode project (or type its path). "
            "It reads everything it can from the project, so the next questions come filled in.")
    if not products.all_products():
        body = ("Welcome to Liftoff. It builds, signs, notarizes, and publishes updates of your Mac apps, the way you "
                "choose. Each app is a product with its own keyword.\n\n" + body)
    return base(d, icon="folder.fill", title="Which app?", body=body,
                fields=[{"label": "Project folder", "value": p["project"]["dir"], "placeholder": "~/Developer/MyApp"}],
                buttons=dict(nav(d), b3=("Choose Folder…", "choose_folder")))


def screen_name(d):
    p = d["p"]
    return base(d, icon="character.cursor.ibeam", title="Name and keywords",
                body="The name is what Alfred shows; the keywords open this product's release window. Use as many "
                     "keywords as you like, separated by commas. Liftoff checks them against all your Alfred workflows.",
                fields=[{"label": "Name", "value": p["name"], "placeholder": "Build %s" % (p["app"] or "MyApp")},
                        {"label": "Keywords", "value": ", ".join(p["aliases"]), "placeholder": "bm, build myapp"},
                        {"label": "App name", "value": p["app"], "placeholder": "MyApp"}],
                buttons=nav(d))


def screen_account(d):
    p = d["p"]
    k = p["account"]["kind"] if d.get("store") is None else "store"
    choices = [choice("Paid Apple Developer account", "Sign with Developer ID and notarize: people open the app with no "
                      "warnings. ($99 a year.)", "paid", k),
               choice("No paid account", "Signed ad hoc, not notarized: people approve it once in System Settings › "
                      "Privacy & Security before it opens. Sparkle updates still work.", "free", k),
               choice("Mac App Store", "Liftoff doesn't release to the App Store.", "store", k)]
    if k == "store":
        return base(d, icon="bag.fill", title="Apple account", choices=choices,
                    body="Mac App Store apps go through Xcode: Product › Archive, then Distribute App › App Store Connect, "
                         "and Apple reviews them. They can't use Sparkle. Liftoff is for apps you distribute yourself "
                         "(your website, GitHub, a bucket). If you sell outside the store too, choose Paid.",
                    buttons={"bLeft": ("Back", "back")})
    return base(d, icon="person.crop.circle.badge.checkmark", title="Apple account",
                body="How will %s be signed? You can switch later." % (p["app"] or "the app"), choices=choices, buttons=nav(d))


def screen_signing(d):
    p, det = d["p"], d["detected"]
    a = p["account"]
    return base(d, icon="signature", title="Signing",
                body="Who signs the app for Developer ID? Notarization uses a login saved with notarytool; the setup "
                     "check shows how to save one.",
                choices=([] if products.built_by_command(p) else
                         [choice("Xcode's Developer ID export", "Xcode signs everything, using your account in Xcode › "
                                 "Settings › Accounts. Needed if the app uses provisioning profiles.", "xcode", a["signing"])])
                        + [choice("Liftoff signs it with your certificate", "No Xcode account needed: Liftoff signs every "
                                "nested piece inside out. For apps without provisioning profiles.", "manual", a["signing"])],
                fields=[{"label": "Team ID", "value": a["team"], "placeholder": det.get("team") or "ABCDE12345"},
                        {"label": "Notary login name", "value": a["notary_profile"], "placeholder": "notary"},
                        {"label": "Certificate (optional)", "value": a["identity"],
                         "placeholder": "Developer ID Application: Your Name (TEAMID)"}],
                buttons=nav(d))


def screen_updates(d):
    p, det = d["p"], d["detected"]
    u = p["updates"]
    cur = ("sparkle-" + u["notes_in_app"]) if u["sparkle"] else "downloads"
    hint = ("The project uses Sparkle." if det.get("sparkle") else
            "The project doesn't use Sparkle yet; the setup check explains how to add it.")
    return base(d, icon="arrow.down.circle.fill", title="Updates", body="How do people get new versions? " + hint,
                choices=[choice("In-app updates, notes in the update window", "Sparkle 2 shows the release notes when it "
                                "offers the update.", "sparkle-embed", cur),
                         choice("In-app updates, notes as a web page", "The update window loads a notes page from your host.",
                                "sparkle-link", cur),
                         choice("In-app updates, no notes", "", "sparkle-none", cur),
                         choice("Downloads only", "No Sparkle: people download each new version themselves (or use "
                                "Homebrew).", "downloads", cur)],
                buttons=nav(d))


def screen_key(d):
    p, det = d["p"], d["detected"]
    u = p["updates"]
    body = ("Sparkle signs every update with a private key; the app checks it with the public key in its Info.plist. "
            "Where is (or will be) the private key?")
    if det.get("pubkey"):
        body += "\n\nThe app already has a public key, so use the key that matches it. Don't make a new one."
    return base(d, icon="key.fill", title="Update key", body=body,
                choices=[choice("In my login Keychain", "Where Sparkle's generate_keys keeps it. Each product can use its "
                                "own account name, or share one.", "keychain", u["key"]),
                         choice("In a file", "A key file you exported (generate_keys -x), for example on an encrypted drive. "
                                "Handy for sharing a key with a team.", "file", u["key"])],
                fields=[{"label": "Keychain account", "value": u["key_account"], "placeholder": "ed25519"},
                        {"label": "Key file", "value": u["key_file"], "placeholder": "/Volumes/Keys/myapp-sparkle.txt"}],
                buttons=nav(d))


def forge_guess(d):
    """(server, repo) for the GitLab or Forgejo screen: the project's remote when it can be that host, else the default."""
    p = d["p"]
    host = hosts.make(p)
    rs, rp = d["detected"].get("remote") or ("", "")
    if not rs or hosts.host_name(rs).lower() in host.others:
        return host.default_server, ""
    return rs, rp


def screen_host(d):
    k = d["p"]["host"]["kind"]
    what = "The zip, disk image, and appcast are" if products.sparkle(d["p"]) else "The disk image and zip are"
    return base(d, icon="globe", title="Where do releases go?",
                body="%s published here. You can change it later." % what,
                choices=[choice("My website (a git repo)", "Liftoff commits the files to your site's repo and pushes; "
                                "GitHub Pages, Netlify, Vercel, Cloudflare Pages deploy it.", "git-site", k),
                         choice("GitHub Releases", "Each version is a release on the app's repo; no website needed. "
                                "In-app updates need the repo to be public.", "github", k),
                         choice("GitLab Releases", "The same on GitLab.com or your own GitLab, with the glab tool.",
                                "gitlab", k),
                         choice("Codeberg, Forgejo, or Gitea Releases", "The same on Codeberg or your own Forgejo or "
                                "Gitea, with the tea tool.", "forgejo", k),
                         choice("S3 or Cloudflare R2", "Uploaded with the aws command-line tool to your bucket.", "s3", k),
                         choice("A folder", "Copied into any folder: a synced drive, a mounted server.", "folder", k),
                         choice("Nowhere: just build it", "Liftoff builds, signs, and packages; you share the files.", "none", k)],
                buttons=nav(d))


def screen_host2(d):
    p = d["p"]
    h = p["host"]
    k = h["kind"]
    if k == "git-site":
        g = h["git_site"]
        return base(d, icon="globe", title="Your website",
                    body="Where the site's repo is on this Mac, which folders in it hold the updates, and their public "
                         "addresses. If the site has a build step, it must copy these folders into the built site.",
                    fields=[{"label": "Site repo", "value": g["repo"], "placeholder": "~/Developer/my-site"},
                            {"label": "Updates folder", "value": g["updates_dir"], "placeholder": "public/updates/myapp"},
                            {"label": "Its address", "value": g["updates_url"], "placeholder": "https://example.com/updates/myapp"},
                            {"label": "Downloads folder", "value": g["downloads_dir"], "placeholder": "(same as updates)"},
                            {"label": "Its address", "value": g["downloads_url"], "placeholder": "(same as updates)"}],
                    buttons=nav(d))
    if k == "github":
        g = h["github"]
        if not products.sparkle(p):
            return base(d, icon="globe", title="GitHub Releases",
                        body="Each release goes to this repo, tagged like your git setting (%s), with the disk image and "
                             "zip attached for people to download." % p["git"]["tag"],
                        fields=[{"label": "Repo", "value": g["repo"], "placeholder": d["detected"].get("github") or "owner/name"},
                                {"label": "Release title", "value": g["title"], "placeholder": "{app} {version}"}],
                        buttons=nav(d))
        return base(d, icon="globe", title="GitHub Releases",
                    body="Releases go to this repo, tagged like your git setting (%s). The appcast can be a file in each "
                         "release (the app reads releases/latest/download/appcast.xml) or a file in the repo served by "
                         "GitHub Pages." % p["git"]["tag"],
                    choices=[choice("Appcast in each release", "Nothing else to set up.", "release", g["appcast"]),
                             choice("Appcast in the repo (GitHub Pages)", "Committed to a folder in the repo.", "repo", g["appcast"])],
                    fields=[{"label": "Repo", "value": g["repo"], "placeholder": d["detected"].get("github") or "owner/name"},
                            {"label": "Appcast folder", "value": g["appcast_dir"], "placeholder": "docs"},
                            {"label": "Appcast address", "value": g["feed_url"], "placeholder": "https://owner.github.io/name/appcast.xml"},
                            {"label": "Release title", "value": g["title"], "placeholder": "{app} {version}"}],
                    buttons=nav(d))
    if k in ("gitlab", "forgejo"):
        g = h[k]
        host = hosts.make(p)
        server, repo = forge_guess(d)
        latest = ("/-/releases/permalink/latest/downloads/appcast.xml" if k == "gitlab"
                  else "/releases/download/latest/appcast.xml")
        body = ("Each release goes to this %s, tagged like your git setting (%s), with the disk image and zip attached "
                "for people to download." % ("project" if k == "gitlab" else "repo", p["git"]["tag"]))
        if products.sparkle(p):
            body += " The appcast is a file in each release; the app reads …%s, the newest release's." % latest
        return base(d, icon="globe", title=host.label if k == "gitlab" else "Codeberg, Forgejo, or Gitea Releases",
                    body=body,
                    fields=[{"label": "Server", "value": g["server"], "placeholder": server},
                            {"label": "Project" if k == "gitlab" else "Repo", "value": g["repo"],
                             "placeholder": repo or ("group/name" if k == "gitlab" else "owner/name")},
                            {"label": "Release title", "value": g["title"], "placeholder": "{app} {version}"}],
                    buttons=nav(d))
    if k == "s3":
        s = h["s3"]
        return base(d, icon="externaldrive.fill.badge.icloud", title="S3 or R2",
                    body="Liftoff uploads with the aws tool, using a profile you set up with aws configure (it never sees "
                         "the keys). For Cloudflare R2, the endpoint is https://<account id>.r2.cloudflarestorage.com.",
                    fields=[{"label": "Bucket", "value": s["bucket"], "placeholder": "my-downloads"},
                            {"label": "Folder", "value": s["prefix"], "placeholder": "apps/myapp"},
                            {"label": "Public address", "value": s["public_url"], "placeholder": "https://downloads.example.com/apps/myapp"},
                            {"label": "Endpoint (R2)", "value": s["endpoint"], "placeholder": "(empty for AWS)"},
                            {"label": "aws profile", "value": s["profile"], "placeholder": "default"}],
                    buttons=nav(d))
    f = h["folder"]
    return base(d, icon="folder.fill", title="A folder",
                body="Liftoff copies each release here. If the folder is served on the web, give its address so the "
                     "app can find updates and Liftoff can check they're live.",
                fields=[{"label": "Folder", "value": f["path"], "placeholder": "~/Dropbox/Releases/MyApp"},
                        {"label": "Public address", "value": f["public_url"], "placeholder": "(optional)"}],
                buttons=nav(d))


def screen_site_page(d):
    p = d["p"]
    g = p["host"]["git_site"]
    if d["mode"] == "new" and not d.get("site_page_seen"):
        d["site_page_seen"] = True
        if not g["page_file"] and not g["page_changelog"]:
            g["page_file"], g["page_changelog"] = sitepage.guess(expand(g["repo"]), g["updates_dir"])
    return base(d, icon="doc.richtext", title="Your app's page",
                body="If the website has a page for %s, each release can keep it current: the version, date, and "
                     "download link in its details file (JSON, or a page's front matter), and the new notes at the top "
                     "of its changelog, in the same commit as the release. Paths are in the site repo; leave a field "
                     "empty to skip it." % (p["app"] or "the app"),
                fields=[{"label": "Details file", "value": g["page_file"], "placeholder": "apps/myapp/app.json"},
                        {"label": "Changelog", "value": g["page_changelog"], "placeholder": "apps/myapp/changelog.md"}],
                buttons=nav(d))


def screen_packages(d):
    pk = d["p"]["packages"]
    lead = ("Sparkle updates use a zip; the disk image is for people downloading the app." if products.sparkle(d["p"])
            else "People download the disk image (or the zip, if you choose none).")
    return base(d, icon="shippingbox.fill", title="Disk image",
                body=lead + " A designed window shows the app and an Applications shortcut to drag it onto; Finder "
                     "lays it out, so macOS asks once to let Alfred control Finder.",
                choices=[choice("Standard design", "A light window with %s's name, an arrow, and \"Drag to "
                                "Applications\". Nothing to set up." % (d["p"]["app"] or "the app"), "default", pk["dmg"]),
                         choice("Customize it", "Your own colors, pattern, title, and tagline, or your own picture, "
                                "with a preview. Next screen.", "styled", pk["dmg"]),
                         choice("Plain disk image", "The app and an Applications shortcut, no layout or permission needed.",
                                "plain", pk["dmg"]),
                         choice("No disk image", "Only the zip.", "none", pk["dmg"])],
                fields=[{"label": "File name", "value": pk["file_name"], "placeholder": "{app}-{version}"},
                        {"label": "Volume name", "value": pk["dmg_volume"], "placeholder": "{app}"}],
                buttons=nav(d))


def screen_dmg_design(d):
    pk = d["p"]["packages"]
    b = nav(d)
    b["b2"] = ("Preview", "dmg_preview")
    return base(d, icon="paintpalette.fill", title="Disk image design",
                body="The window people see when they open the disk image. Colors are hex values: the background runs "
                     "from its first color at the top to its second at the bottom; Text colors are the tagline and hint, "
                     "then (optionally) the title and arrow. Finder writes the icons' names in "
                     "black, so on dark colors a light card goes behind each icon. A picture of your own (640×420 PNG, "
                     "with a @2x file beside it) replaces everything else. Click Preview to see it with your app's icon.",
                choices=[choice("Plain", "Just the colors.", "none", pk["dmg_pattern"]),
                         choice("Ruled page", "Faint lines and a margin, like a notebook.", "ruled", pk["dmg_pattern"]),
                         choice("Dots", "A fine dot grid.", "dots", pk["dmg_pattern"]),
                         choice("Grid", "Faint squares, like graph paper.", "grid", pk["dmg_pattern"])],
                fields=[{"label": "Title", "value": pk["dmg_title"], "placeholder": "{app} (empty for none)"},
                        {"label": "Tagline", "value": pk["dmg_tagline"], "placeholder": "(optional) a short line under the title"},
                        {"label": "Background", "value": ", ".join(pk["dmg_colors"]), "placeholder": "top, bottom: #F8F9FC, #E7ECF5"},
                        {"label": "Text colors", "value": ", ".join(c for c in (pk["dmg_text_color"], pk["dmg_accent"]) if c),
                         "placeholder": "text, then title and arrow: #4A5263, #1F2A44"},
                        {"label": "Own picture", "value": pk["dmg_background"], "placeholder": "(optional) ~/Pictures/dmg.png"}],
                buttons=b)


def screen_versions(d):
    v = d["p"]["version"]["style"]
    return base(d, icon="number", title="Version numbers", body="How should Liftoff suggest the next version? You can "
                "always change the suggestion before building.",
                choices=[choice("Semantic: 1.4.2", "Pick fix, feature, or big change; Liftoff bumps the right part.", "semver", v),
                         choice("Calendar: 2026.12.1", "Year, month, and a count within the month.", "calendar", v),
                         choice("I'll type it", "No suggestion beyond the current version.", "manual", v)],
                buttons=nav(d))


def screen_builds(d):
    b = d["p"]["version"]["build"]
    return base(d, icon="number.square", title="Build numbers",
                body="Sparkle compares build numbers (CFBundleVersion), so each release's must be higher than the last. "
                     "Liftoff always checks that.",
                choices=[choice("One more each release", "42 → 43", "increment", b),
                         choice("Today's date", "2026121101 (a counter at the end for several a day)", "date", b),
                         choice("Number of commits", "From git rev-list --count", "commits", b),
                         choice("I'll type it", "Liftoff suggests one more", "manual", b)],
                buttons=nav(d))


def screen_notes(d):
    n = d["p"]["notes"]
    return base(d, icon="text.badge.plus", title="Release notes",
                body="Where should the notes start? Drafting with Claude sends the release's commit messages and code "
                     "changes to Anthropic through Claude Code. The changelog file is optional: leave it empty for none.",
                choices=[choice("Claude drafts them", "You edit the draft before building." +
                                ("" if which("claude") else " (Claude Code isn't installed on this Mac.)"), "claude", n["source"]),
                         choice("From commit messages", "Each commit since the last release becomes a line.", "commits", n["source"]),
                         choice("I'll write them", "", "typed", n["source"])],
                fields=[{"label": "Changelog file", "value": n["changelog"], "placeholder": "CHANGELOG.md"},
                        {"label": "Heading", "value": n["heading"], "placeholder": "## {version} — {date}"},
                        {"label": "Guidance for Claude", "value": n["guidance"], "placeholder": "e.g. friendly, for designers"}],
                buttons=nav(d))


GIT_CHOICES = [("push-version", "Commit the release's files, tag, and push", "Only the version and changelog changes."),
               ("push-all", "Commit everything, tag, and push", "All uncommitted changes go into the release commit."),
               ("tag-version", "Commit the release's files and tag", "You push when you like."),
               ("tag-all", "Commit everything and tag", "You push when you like."),
               ("none", "Leave git to me", "Liftoff doesn't commit or tag.")]


def screen_git(d):
    g = d["p"]["git"]
    cur = "none" if g["after"] == "none" else "%s-%s" % (g["after"], g["files"])
    body = "After a release is live, what should happen to the code?"
    if hosts.make(d["p"]).tags_release:
        body += (" With %s, the commit and tag are pushed before the release is made, so the release points at it."
                 % hosts.make(d["p"]).label)
    return base(d, icon="arrow.triangle.branch", title="After release", body=body,
                choices=[choice(t, s, v, cur) for v, t, s in GIT_CHOICES],
                fields=[{"label": "Tag", "value": g["tag"], "placeholder": "v{version}"},
                        {"label": "Commit message", "value": g["message"], "placeholder": "{app} {version}: {first_note}"},
                        {"label": "Remote", "value": g["remote"], "placeholder": "origin"}],
                buttons=nav(d))


def screen_extras(d):
    p = d["p"]
    cur = "ask" if p["confirm_publish"] else "auto"
    return base(d, icon="slider.horizontal.below.rectangle", title="Extras",
                body="Optional commands run in the project folder: before building (tests, lint, xcodegen generate) and "
                     "after the release is live (a Homebrew cask bump, a dSYM upload, a message). After-release commands "
                     "get SHIP_VERSION, SHIP_BUILD, SHIP_ZIP_URL, SHIP_DMG_URL, SHIP_FEED_URL, SHIP_NOTES.",
                choices=[choice("Ask me before publishing", "", "ask", cur),
                         choice("Publish as soon as it's built", "", "auto", cur)],
                fields=[{"label": "Before build", "value": p["hooks"]["before_build"], "placeholder": "(optional) swift test"},
                        {"label": "After release", "value": p["hooks"]["after_release"], "placeholder": "(optional)"},
                        {"label": "Live check (seconds)", "value": str(p["live_timeout"]), "placeholder": "600"}],
                buttons=nav(d))


def screen_review(d):
    p = d["p"]
    lines = ["%s — %s" % (t, summary(d, k)) for k, t in visible_steps(d) if k != "review"]
    b = {"bPrimary": ("Create %s" % p["name"] if d["mode"] == "new" else "Save", "save"), "bLeft": ("Back", "back")}
    if d["mode"] == "edit":
        b["b1"] = ("Remove…", "remove")
        b["b2"] = ("Edit Settings File", "open_file")
        b["b3"] = ("Start from the Top", "top")
    body = "\n".join(lines)
    body += ("\n\nKeywords: %s. After you create it, Liftoff checks this Mac for everything %s needs and helps with "
             "anything missing." % (", ".join(p["aliases"]), p["app"]) if d["mode"] == "new" else
             "\n\nKeywords: %s. Every setting is also in the settings file, with a few more (keep, notes heading, Xcode "
             "path); the README lists them all." % ", ".join(p["aliases"]))
    return base(d, icon="checklist", title="Review", body=body, buttons=b)


# ------------------------------------------------------------------ actions

def act(ctx, slot, fields, notes_text):
    d = draft()
    if not resumable(d, ctx):
        if ctx.startswith("edit:"):
            p = products.get(ctx[5:])
            if p:
                return start_edit(p)
        d = start_new(ctx)
    if slot.startswith("c") and slot[1:].isdigit():
        values = d.get("choice_values") or []
        i = int(slot[1:])
        if i < len(values):
            keep_fields(d, fields)
            return pick(d, values[i])
        return show(d)
    action = (d.get("buttons") or {}).get(slot, "")
    log(None, "wizard %s: %s → %s" % (d["step"], slot, action))
    from .flow import side_effect
    if side_effect(action):
        return {"update": {"ids": {"status": {"text": "Copied." if action.startswith("copy:") else "",
                                              "colour": "systemGreenColor"}}}}
    if action == "update_self":
        return selfupdate.install()
    if action == "dmg_preview":
        try:
            apply_fields(d, fields)
        except Fail as f:
            return show(d, f.message)
        put(d)
        try:
            shown = dmg_preview(d)
        except Fail as f:
            return show(d, "%s: %s" % (f.title, f.message))
        run(["open", shown])
        return show(d, "Preview opened. Change anything and click Preview again.", tone="green")
    if action == "choose_folder":
        r = run(["osascript", "-e", 'POSIX path of (choose folder with prompt "Choose the folder with your app\'s Xcode project")'],
                timeout=600)
        if r.returncode == 0 and r.stdout.strip():
            d["p"]["project"]["dir"] = short(r.stdout.strip().rstrip("/"))
            d.pop("pick", None)
            put(d)
            return apply_and_next(d, [d["p"]["project"]["dir"]])
        return show(d)
    if action == "back":
        keep_fields(d, fields)
        if d["step"] == "project" and d.get("pick"):
            d.pop("pick")
            put(d)
            return show(d)
        return go(d, -1)
    if action == "next":
        return apply_and_next(d, fields)
    if action == "to_review":
        try:
            apply_fields(d, fields)
        except Fail as f:
            return show(d, f.message)
        d["step"] = "review"
        put(d)
        return show(d)
    if action == "close":
        return {"finish": {}}
    if action == "top":
        d["step"] = "project"
        put(d)
        return show(d)
    if action == "save":
        return save_product(d)
    if action == "open_file":
        run(["open", "-t", products.path_for(d["p"]["id"])])
        return None
    if action == "remove":
        d["step"] = "review"
        put(d)
        sc = base(d, icon="trash.fill", tone="red", title="Remove %s?" % d["p"]["name"],
                  body="Liftoff forgets this product and removes its keywords (%s). Nothing in the project, the host, or "
                       "your releases changes, and its logs stay. You can set it up again with %s any time."
                       % (", ".join(d["p"]["aliases"]), workflow.new_keyword()),
                  buttons={"bPrimary": ("Remove", "remove_yes"), "bLeft": ("Cancel", "cancel_remove")})
        return sc
    if action == "cancel_remove":
        return show(d)
    if action == "remove_yes":
        pid = d["p"]["id"]
        products.remove(pid)
        workflow.sync_keywords()
        log(pid, "removed product")
        os.remove(DRAFT)
        return {"finish": {}}
    if action == "open_product":
        from . import flow
        p = products.get(d["p"]["id"])
        products.set_current(p["id"])
        return flow.check(p, force=True)
    return show(d)


def dmg_preview(d):
    """Draws the disk image window with the app's icon and returns the picture's path (or the own picture's)."""
    from . import packaging, icons
    p = d["p"]
    own = expand(p["packages"]["dmg_background"])
    if own:
        return own
    folder = os.path.join(STATE_DIR, "_wizard-dmg")
    shutil.rmtree(folder, ignore_errors=True)
    icon = ""
    try:
        src = wizard_icon(d) or (icons.find_in_project(products.project_dir(p)) if p["project"].get("dir") else "")
    except Exception:
        src = ""
    if src:
        icon = src if src.endswith(".png") else os.path.join(folder, "icon.png")
        if icon != src and not icons._to_png(src, icon):
            icon = ""
    packaging.draw_background(p, folder, preview_icon=icon)
    return os.path.join(folder, "preview.png")


def keep_fields(d, fields):
    try:
        apply_fields(d, fields, strict=False)
    except Fail:
        pass
    put(d)


def go(d, delta):
    keys = [k for k, _ in visible_steps(d)]
    i = keys.index(d["step"]) if d["step"] in keys else 0
    d["step"] = keys[max(0, min(len(keys) - 1, i + delta))]
    put(d)
    return show(d)


def apply_and_next(d, fields):
    try:
        apply_fields(d, fields)
    except Fail as f:
        put(d)
        return show(d, f.message)
    if d["step"] == "project" and d.get("pick"):
        return show(d)
    if d["step"] == "review":
        return save_product(d)
    if d["mode"] == "edit" and d["step"] != "review":
        pass
    return go(d, 1)


def pick(d, value):
    p = d["p"]
    step = d["step"]
    if step == "project":
        if d.get("pick") == "project":
            p["project"]["file"] = value
            put(d)
            return detect_schemes(d)
        if d.get("pick") == "scheme":
            p["project"]["scheme"] = value
            d.pop("pick", None)
            put(d)
            return after_project(d)
    elif step == "account":
        if value == "store":
            d["store"] = True
        else:
            d["store"] = None
            p["account"]["kind"] = value
    elif step == "signing":
        p["account"]["signing"] = value
    elif step == "updates":
        if value == "downloads":
            p["updates"]["sparkle"] = False
        else:
            p["updates"]["sparkle"] = True
            p["updates"]["notes_in_app"] = value.split("-", 1)[1]
    elif step == "key":
        p["updates"]["key"] = value
    elif step == "host":
        p["host"]["kind"] = value
    elif step == "host2":
        p["host"]["github"]["appcast"] = value
    elif step == "packages":
        p["packages"]["dmg"] = value
    elif step == "dmg_design":
        p["packages"]["dmg_pattern"] = value
    elif step == "versions":
        p["version"]["style"] = value
    elif step == "builds":
        p["version"]["build"] = value
    elif step == "notes":
        p["notes"]["source"] = value
    elif step == "git":
        if value == "none":
            p["git"]["after"] = "none"
        else:
            p["git"]["after"], p["git"]["files"] = value.split("-")
    elif step == "extras":
        p["confirm_publish"] = value == "ask"
    put(d)
    return show(d)


def _f(fields, i):
    return (fields[i] if i < len(fields) else "").strip()


def apply_fields(d, fields, strict=True):
    p = d["p"]
    step = d["step"]
    if step == "project":
        if d.get("pick") == "command":
            pr = p["project"]
            pr["command"], pr["app_path"], pr["plist"], pr["entitlements"] = (_f(fields, i) for i in range(4))
            if not strict:
                return
            pdir = expand(pr["dir"])
            if not pr["command"]:
                raise Fail("Build command", "Type the command that builds the app, like scripts/build.sh or make app.")
            if not pr["app_path"].endswith(".app"):
                raise Fail("App it makes", "Type where the command puts the app, relative to the project folder, "
                           "like build/MyApp.app.")
            if not os.path.isfile(os.path.join(pdir, pr["plist"])):
                raise Fail("Info.plist not found", "There's no %s in %s. Type the path of the Info.plist the build "
                           "puts in the app." % (pr["plist"] or "Info.plist", short(pdir)))
            if pr["entitlements"] and not os.path.isfile(os.path.join(pdir, pr["entitlements"])):
                raise Fail("Entitlements not found", "There's no %s in %s." % (pr["entitlements"], short(pdir)))
            d.pop("pick", None)
            after_project(d, show_after=False)
            return
        if d.get("pick") == "scheme" and _f(fields, 0):
            p["project"]["scheme"] = _f(fields, 0)
            d.pop("pick", None)
            return
        if d.get("pick"):
            if strict:
                raise Fail("Choose one", "Click one of the choices.")
            return
        folder = _f(fields, 0) or p["project"]["dir"]
        if not strict:
            p["project"]["dir"] = folder
            return
        if not folder or not os.path.isdir(expand(folder)):
            raise Fail("Folder not found", "Type the path of your app's project folder, or click Choose Folder….")
        p["project"]["dir"] = short(expand(folder))
        found = xcode.detect(folder)
        d["detected"]["found"] = found
        options = found["workspaces"] + found["projects"]
        if not options:
            cmd = xcode.detect_command(folder)
            if cmd["command"] or cmd["plist"] or "swiftpm" in found["other"]:
                pr = p["project"]
                pr["kind"] = "command"
                for k in ("command", "app_path", "plist"):
                    pr[k] = pr[k] or cmd[k]
                d["pick"] = "command"
                return
            kinds = [xcode.OTHER_KINDS[k] for k in found["other"] if k in xcode.OTHER_KINDS]
            raise Fail("No Xcode project here", kinds[0][1] if kinds else
                       "There's no .xcodeproj or .xcworkspace in %s (or one folder down)." % short(expand(folder)))
        p["project"]["kind"] = "xcode"
        if "xcodegen" in found["other"] and not p["hooks"]["before_build"]:
            p["hooks"]["before_build"] = "xcodegen generate"
        if len(options) > 1 and p["project"]["file"] not in options:
            d["pick"] = "project"
            return
        p["project"]["file"] = p["project"]["file"] if p["project"]["file"] in options else options[0]
        detect_schemes(d, show_after=False)
        return
    if step == "name":
        name, kw, app = _f(fields, 0), _f(fields, 1), _f(fields, 2)
        if app:
            p["app"] = app
        if name:
            p["name"] = name
        aliases = []
        for a in re.split(r"\s*,\s*", kw):
            a = a.strip()
            if a and a.lower() not in [x.lower() for x in aliases]:
                aliases.append(a)
        p["aliases"] = aliases if (aliases or not strict) else p["aliases"]
        if not strict:
            return
        if not p["name"]:
            raise Fail("Name it", "Give the product a name, like \"Build %s\"." % (p["app"] or "MyApp"))
        if not p["aliases"]:
            raise Fail("Add a keyword", "Add at least one keyword to open it, like %s." % initials(p["name"]))
        bad = [a for a in p["aliases"] if len(a) < 2 or len(a) > 40]
        if bad:
            raise Fail("Check the keywords", "Keywords need 2 to 40 characters: %s." % ", ".join(bad))
        taken = workflow.clashes(p["aliases"], product_id=p["id"] or None)
        if taken:
            raise Fail("Keyword taken", "; ".join("\"%s\" is already %s" % (a, w if w.startswith(("your", "Liftoff")) else
                                                                            "used by the workflow \"%s\"" % w) for a, w in taken)
                       + ". Choose another keyword.")
        return
    if step == "signing":
        team, prof, ident = _f(fields, 0).upper(), _f(fields, 1), _f(fields, 2)
        p["account"]["team"] = team or p["account"]["team"]
        p["account"]["notary_profile"] = prof or p["account"]["notary_profile"] or "notary"
        p["account"]["identity"] = ident
        if strict and not re.fullmatch(r"[A-Z0-9]{10}", p["account"]["team"] or ""):
            raise Fail("Team ID", "The Team ID is 10 letters and digits (developer.apple.com › Account › Membership).")
        return
    if step == "account" and strict and d.get("store"):
        raise Fail("Mac App Store", "Liftoff doesn't release to the Mac App Store. Choose another option, or close this window.")
    if step == "key":
        acct, path = _f(fields, 0), _f(fields, 1)
        p["updates"]["key_account"] = acct or p["updates"]["key_account"] or "ed25519"
        p["updates"]["key_file"] = path
        if strict and p["updates"]["key"] == "file" and not path:
            raise Fail("Key file", "Type the path of the key file (it doesn't need to exist yet).")
        return
    if step == "site_page":
        g = p["host"]["git_site"]
        g["page_file"], g["page_changelog"] = _f(fields, 0).strip("/"), _f(fields, 1).strip("/")
        if strict:
            repo = expand(g["repo"])
            if g["page_file"]:
                why = sitepage.problem(os.path.join(repo, g["page_file"]))
                if why:
                    raise Fail("Details file", why)
            if g["page_changelog"] and not os.path.isdir(os.path.dirname(os.path.join(repo, g["page_changelog"]))):
                raise Fail("Changelog", "There's no folder for %s in the website repo." % g["page_changelog"])
        return
    if step == "host2":
        k = p["host"]["kind"]
        if k == "git-site":
            g = p["host"]["git_site"]
            g["repo"], g["updates_dir"], g["updates_url"], g["downloads_dir"], g["downloads_url"] = [_f(fields, i) for i in range(5)]
            g["updates_dir"], g["downloads_dir"] = g["updates_dir"].strip("/"), g["downloads_dir"].strip("/")
            if strict:
                if not os.path.isdir(os.path.join(expand(g["repo"]), ".git")):
                    raise Fail("Site repo", "There's no git repo at %s. Type the folder of your website's repo." % (g["repo"] or "that path"))
                if not g["updates_dir"]:
                    raise Fail("Updates folder", "Type the folder in the repo for updates, like public/updates/%s." % products.slug(p["app"]))
                for u in (g["updates_url"], g["downloads_url"]):
                    if u and not u.startswith("https://"):
                        raise Fail("Address", "Addresses start with https:// (Sparkle requires https).")
                if not g["updates_url"]:
                    raise Fail("Address", "Type the public address of the updates folder.")
        elif k == "github":
            g = p["host"]["github"]
            if not products.sparkle(p):
                g["repo"], g["title"] = _f(fields, 0), _f(fields, 1) or "{app} {version}"
            else:
                g["repo"], g["appcast_dir"], g["feed_url"], g["title"] = (_f(fields, 0), _f(fields, 1) or "docs",
                                                                          _f(fields, 2), _f(fields, 3) or "{app} {version}")
            if strict and g["repo"] and not re.fullmatch(r"[\w.-]+/[\w.-]+", g["repo"]):
                raise Fail("Repo", "Type the repo as owner/name.")
            if strict and not g["repo"] and not d["detected"].get("github"):
                raise Fail("Repo", "The project has no GitHub remote. Type the repo as owner/name.")
            if strict and g["appcast"] == "repo" and not g["feed_url"].startswith("https://"):
                raise Fail("Appcast address", "With the appcast in the repo, type its public https address.")
        elif k in ("gitlab", "forgejo"):
            g = p["host"][k]
            server, repo = forge_guess(d)
            g["server"], g["repo"], g["title"] = (_f(fields, 0).rstrip("/") or server, _f(fields, 1).strip("/"),
                                                  _f(fields, 2) or "{app} {version}")
            if not g["repo"] and hosts.host_name(g["server"]) == hosts.host_name(server):
                g["repo"] = repo
            if strict:
                if g["server"] and not re.fullmatch(r"https?://[\w.-]+(:\d+)?(/[\w.~-]+)*", g["server"]):
                    raise Fail("Server", "Type the server's address, like %s." % hosts.make(p).default_server)
                if products.sparkle(p) and g["server"].startswith("http://"):
                    raise Fail("Server", "In-app updates need an https:// address (Sparkle requires https).")
                if g["repo"] and not re.fullmatch(r"[\w.-]+(/[\w.-]+)+" if k == "gitlab" else r"[\w.-]+/[\w.-]+", g["repo"]):
                    raise Fail("Repo", "Type the project as group/name." if k == "gitlab" else "Type the repo as owner/name.")
                if not g["repo"]:
                    raise Fail("Repo", "The project's git remote isn't on that server. Type the %s."
                               % ("project as group/name" if k == "gitlab" else "repo as owner/name"))
        elif k == "s3":
            s = p["host"]["s3"]
            s["bucket"], s["prefix"], s["public_url"], s["endpoint"], s["profile"] = [_f(fields, i) for i in range(5)]
            s["prefix"] = s["prefix"].strip("/")
            if strict and (not s["bucket"] or not s["public_url"].startswith("https://")):
                raise Fail("Bucket and address", "Type the bucket and the folder's public https address.")
        elif k == "folder":
            f = p["host"]["folder"]
            f["path"], f["public_url"] = _f(fields, 0), _f(fields, 1)
            if strict and not os.path.isdir(expand(f["path"])):
                raise Fail("Folder", "That folder isn't there. Type the path of an existing folder.")
        return
    if step == "packages":
        pk = p["packages"]
        pk["file_name"] = _f(fields, 0) or "{app}-{version}"
        pk["dmg_volume"] = _f(fields, 1) or "{app}"
        if strict and "{version}" not in pk["file_name"]:
            raise Fail("File name", "The file name needs {version} in it, so each release's files are different.")
        return
    if step == "dmg_design":
        pk = p["packages"]
        pk["dmg_title"], pk["dmg_tagline"] = _f(fields, 0), _f(fields, 1)

        def hexes(label, text, many=False):
            vals = [c.strip() for c in text.split(",") if c.strip()] if many else ([text] if text else [])
            if strict and not all(re.fullmatch(r"#?[0-9A-Fa-f]{6}", c) for c in vals):
                raise Fail(label, "Colors are hex values like #1E2B4A%s." % (", separated by a comma" if many else ""))
            return [c if c.startswith("#") else "#" + c for c in vals]
        colors = hexes("Background", _f(fields, 2), many=True)
        if colors:
            pk["dmg_colors"] = colors[:2]
        texts = hexes("Text colors", _f(fields, 3), many=True)
        pk["dmg_text_color"] = texts[0] if texts else "#4A5263"
        pk["dmg_accent"] = texts[1] if len(texts) > 1 else ""
        pk["dmg_background"] = _f(fields, 4)
        if strict and pk["dmg_background"] and not os.path.exists(expand(pk["dmg_background"])):
            raise Fail("Picture", "The background picture isn't there. Fix the path or clear it to use the design.")
        return
    if step == "notes":
        n = p["notes"]
        n["changelog"], n["heading"], n["guidance"] = _f(fields, 0), _f(fields, 1) or "## {version} — {date}", _f(fields, 2)
        if strict and "{version}" not in n["heading"]:
            raise Fail("Heading", "The heading needs {version} in it.")
        return
    if step == "git":
        g = p["git"]
        g["tag"], g["message"], g["remote"] = (_f(fields, 0) or "v{version}", _f(fields, 1) or "{app} {version}: {first_note}",
                                               _f(fields, 2) or "origin")
        if strict and "{version}" not in g["tag"]:
            raise Fail("Tag", "The tag needs {version} in it.")
        return
    if step == "extras":
        p["hooks"]["before_build"], p["hooks"]["after_release"] = _f(fields, 0), _f(fields, 1)
        t = _f(fields, 2)
        if t:
            if strict and not t.isdigit():
                raise Fail("Live check", "The live check time is a number of seconds.")
            if t.isdigit():
                p["live_timeout"] = max(60, int(t))
        return


def detect_schemes(d, show_after=True):
    p = d["p"]
    try:
        sch = xcode.schemes(expand(p["project"]["dir"]), p["project"]["file"])
    except Fail as f:
        d["pick"] = None
        put(d)
        if show_after:
            return show(d, f.message)
        raise
    d["detected"]["schemes"] = sch
    if not sch:
        d.pop("pick", None)
        put(d)
        raise Fail("No shared schemes", "%s has no schemes Liftoff can see. In Xcode: Product › Scheme › Manage Schemes, "
                   "tick Shared for the app's scheme." % p["project"]["file"])
    app_like = [s for s in sch if s.lower() == os.path.splitext(os.path.basename(p["project"]["file"]))[0].lower()]
    if p["project"]["scheme"] in sch:
        pass
    elif len(sch) == 1 or app_like:
        p["project"]["scheme"] = app_like[0] if app_like else sch[0]
    else:
        d["pick"] = "scheme"
        put(d)
        return show(d) if show_after else None
    d.pop("pick", None)
    put(d)
    if show_after:
        return after_project(d)
    after_project(d, show_after=False)


def after_project(d, show_after=True):
    """Reads the project and fills in sensible defaults for the next questions."""
    p = d["p"]
    det = d["detected"]
    tmp = copy.deepcopy(p)
    tmp["id"] = tmp["id"] or "_wizard"
    try:
        s = xcode.settings(tmp, fresh=True)
    except Fail as f:
        if show_after:
            return show(d, f.message)
        raise
    info = xcode.info_plist(tmp, s)
    app = s.get("PRODUCT_NAME") or os.path.splitext(os.path.basename(p["project"]["file"]))[0]
    det.update(team=s.get("DEVELOPMENT_TEAM", ""), sparkle=xcode.uses_sparkle(tmp), pubkey=info.get("SUPublicEDKey", ""),
               feed=info.get("SUFeedURL", ""), bundle=s.get("PRODUCT_BUNDLE_IDENTIFIER", ""),
               github=hosts.github_repo_of(expand(p["project"]["dir"])), version=info.get("CFBundleShortVersionString"),
               remote=hosts.remote_of(expand(p["project"]["dir"]), p["git"]["remote"]))
    if d["mode"] == "new":
        p["app"] = p["app"] or app
        p["name"] = p["name"] or "Build %s" % app
        p["aliases"] = p["aliases"] or [initials(p["name"]), p["name"].lower()]
        p["account"]["team"] = p["account"]["team"] or det["team"] or developer_id_team()
        if products.built_by_command(p):
            p["account"]["signing"] = "manual"
        # Follow the project: in-app updates only when it already has Sparkle (it can be switched on later).
        p["updates"]["sparkle"] = bool(det["sparkle"])
        if det["github"] and not p["host"]["github"]["repo"]:
            p["host"]["github"]["repo"] = det["github"]
        if not which("claude"):
            p["notes"]["source"] = "commits"
    put(d)
    if show_after:
        return go(d, 1)


def developer_id_team():
    """The team of this Mac's Developer ID Application certificate, when there's exactly one team to pick."""
    from . import build
    teams = {m.group(1) for _, name in build.identities() if name.startswith("Developer ID Application:")
             for m in [re.search(r"\(([A-Z0-9]{10})\)$", name)] if m}
    return teams.pop() if len(teams) == 1 else ""


def initials(name):
    words = re.findall(r"[A-Za-z0-9]+", name)
    return "".join(w[0] for w in words).lower() or "app"


def save_product(d):
    p = d["p"]
    has_project = (p["project"]["command"] and p["project"]["plist"]) if products.built_by_command(p) else \
        (p["project"]["file"] and p["project"]["scheme"])
    if not has_project or not p["aliases"] or not p["name"]:
        d["step"] = "project" if not has_project else "name"
        put(d)
        return show(d, "Finish this step first.")
    taken = workflow.clashes(p["aliases"], product_id=p["id"] or None)
    if taken:
        d["step"] = "name"
        put(d)
        return show(d, "Keyword taken: " + ", ".join("\"%s\"" % a for a, _ in taken))
    if d["mode"] == "new":
        p["id"] = products.unique_id(p["app"] or p["name"])
    saved = products.put(p)
    xcode.forget(saved)
    wd = workflow.sync_keywords()
    log(saved["id"], "%s product %s" % ("created" if d["mode"] == "new" else "saved", saved["name"]))
    d["mode"], d["p"], d["base"] = "edit", saved, copy.deepcopy(saved)
    d["token"] = "edit:" + saved["id"]
    put(d)
    products.set_current(saved["id"])
    kw = ", ".join(saved["aliases"])
    needs = (["certificate", "notarization"] if products.paid(saved) else []) + \
        (["update key"] if products.sparkle(saved) else []) + (["hosting"] if saved["host"]["kind"] != "none" else [])
    body = ("Type %s in Alfred to open it. Next, Liftoff checks this Mac for everything %s needs%s and helps with "
            "anything missing." % (kw, saved["app"], " (%s)" % ", ".join(needs) if needs else ""))
    if not wd:
        body += "\n\n(The Alfred workflow isn't installed from this copy, so its keywords weren't added.)"
    sc = base(d, icon="checkmark.seal.fill", tone="green", title="%s is ready" % saved["name"], body=body,
              buttons={"bPrimary": ("Check This Mac", "open_product"), "bLeft": ("Close", "close")})
    return sc
