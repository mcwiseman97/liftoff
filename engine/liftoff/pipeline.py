"""The release steps that run as background jobs.

build:    before-build hook → archive → sign (Xcode export or Liftoff) → verify → notarize + staple → zip, disk image
          (+ notarize) → notes → appcast → latest.json, all staged in the product's state folder
publish:  (a code host's releases: save the code first, so the release's tag is the release's commit) → newer-release check →
          host upload (update files before the feed) → wait until live → save the code → after-release hook
wait:     the live check alone (fetch latest.json and the appcast, and check every file's URL and size)
save:     commit, tag, and push, as the product's git setting says
pullback: take a release out of the feed (and latest.json), so no one else gets it
"""

import datetime
import json
import os
import re
import shutil
import time

from .util import Fail, run, git, load, save, write_text, sha256, log, vtuple, ENV
from . import icons, products, state, xcode, build as B, packaging, sparkle as sp, hosts, changelog, net


def run_hook(p, which, phase, extra_env=None):
    cmd = (p["hooks"].get(which) or "").strip()
    if not cmd:
        return
    phase("Running your %s command" % ("before-build" if which == "before_build" else "after-release"))
    r = run(["/bin/zsh", "-lc", cmd], cwd=products.project_dir(p), timeout=3600, env=extra_env or {})
    print(r.stdout[-20000:], r.stderr[-20000:], sep="\n", flush=True)
    if r.returncode != 0:
        raise Fail("Your %s command failed" % ("before-build" if which == "before_build" else "after-release"),
                   "\"%s\" exited with %d:\n%s\n\nFix it (or change it in Settings › Extras), then try again."
                   % (cmd, r.returncode, (r.stderr or r.stdout).strip()[-600:]), [("Settings", "settings")])


# ------------------------------------------------------------------ build

def job_build(p, j, phase):
    version, build = j["version"], str(j["build"])
    host = hosts.make(p)
    work = B.work_dir(p, build)
    prog = B.progress_file(work)
    logf = os.path.join(work, "build.log")
    st = load(prog)
    stamp = B.source_stamp(p)
    if st.get("stamp") != stamp or st.get("version") != version or not stamp:
        shutil.rmtree(work, ignore_errors=True)
        work = B.work_dir(p, build)
        st = {"stamp": stamp, "version": version}
        save(prog, st)

    app = st.get("app")
    if not (app and os.path.isdir(app) and st.get("signed")):
        run_hook(p, "before_build", phase)
        xcode.forget(p)
        v, b = xcode.versions(p, xcode.settings(p, fresh=True))
        if (v, b) != (version, build):
            raise Fail("The project's version changed", "The project now says %s (build %s), not %s (%s). Click Check "
                       "Again to start from what the project says." % (v, b, version, build))
        if products.built_by_command(p):
            app = B.build_with_command(p, work, phase, logf)
            B.sign_all(p, app, phase, logf)
        elif products.paid(p) and p["account"]["signing"] == "xcode":
            arch, archived_app = B.archive(p, work, phase, logf)
            app = B.export(p, arch, work, phase, logf)
            if B.needs_resign(app):
                phase("Re-signing helpers Xcode left ad hoc", 0.34)
                B.sign_all(p, app, phase, logf)
        else:
            arch, archived_app = B.archive(p, work, phase, logf)
            app = os.path.join(work, "export", os.path.basename(archived_app))
            shutil.rmtree(os.path.dirname(app), ignore_errors=True)
            os.makedirs(os.path.dirname(app))
            r = run(["ditto", archived_app, app], timeout=600)
            if r.returncode != 0:
                raise Fail("Couldn't copy the app out of the archive", r.stderr.strip()[-300:])
            B.sign_all(p, app, phase, logf)
        phase("Checking the signature", 0.4)
        B.verify(p, app, logf)
        pub = sp.public_key(p) if products.sparkle(p) else ""
        B.check_sparkle_in_app(p, app, version, build, host.feed_url() if products.sparkle(p) else "", pub)
        st.update(app=app, signed=True)
        save(prog, st)

    if products.paid(p) and not st.get("app_notarized"):
        B.notarize(p, app, p["app"], phase, 0.45, prog, "app", logf)
        st = load(prog)
        st["app_notarized"] = True
        save(prog, st)
    B.gatekeeper(p, app)

    out = state.staged_dir(p, build)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    base = products.file_base(p, version)
    files = {}
    order = []

    try:
        icons.refresh(p, app=app)          # the built app's icon becomes the product's icon in Alfred
    except Exception:
        pass
    phase("Zipping the app", 0.62)
    zip_name = base + ".zip"
    packaging.make_zip(app, os.path.join(out, zip_name))
    files[zip_name] = "zip"
    order.append(zip_name)

    dmg_name = None
    if p["packages"]["dmg"] != "none":
        dmg_name = base + ".dmg"
        dpath = os.path.join(out, dmg_name)
        if st.get("dmg_notarized") and os.path.exists(os.path.join(work, dmg_name)):
            shutil.copy2(os.path.join(work, dmg_name), dpath)
        else:
            phase("Making the disk image", 0.66)
            packaging.make_dmg(p, app, os.path.join(work, dmg_name), version)
            if products.paid(p):
                B.notarize(p, os.path.join(work, dmg_name), "the disk image", phase, 0.7, prog, "dmg", logf)
                st = load(prog)
                st["dmg_notarized"] = True
                save(prog, st)
            shutil.copy2(os.path.join(work, dmg_name), dpath)
        files[dmg_name] = "dmg"
        order.append(dmg_name)

    phase("Writing the release notes", 0.86)
    notes = j.get("notes") or []
    notes_md = base + ".md"
    write_text(os.path.join(out, notes_md), changelog.notes_markdown(notes))
    files[notes_md] = "notes"
    notes_html_name = None
    if products.sparkle(p) and p["updates"]["notes_in_app"] == "link":
        notes_html_name = base + ".html"
        write_text(os.path.join(out, notes_html_name), changelog.notes_page(p, version, notes))
        files[notes_html_name] = "notes"
        order.append(notes_html_name)

    sizes = {n: os.path.getsize(os.path.join(out, n)) for n in files}
    urls = {n: host.file_url(n, version, dmg=(n == dmg_name)) for n in files}

    if products.sparkle(p):
        phase("Signing the update and writing the appcast", 0.9)
        sig, length = sp.sign(p, os.path.join(out, zip_name))
        info = B.app_info(app)
        item = sp.make_item(p, version, build, urls[zip_name], sig, length, info.get("LSMinimumSystemVersion", ""),
                            notes_html=changelog.notes_html(notes),
                            notes_url=urls.get(notes_html_name, "") if notes_html_name else "")
        found, prev = host.read_published("appcast.xml")
        text = sp.merge(p, prev if found else "", item, link=j.get("link", ""))
        write_text(os.path.join(out, "appcast.xml"), text)
        files["appcast.xml"] = "feed"

    latest = {"app": p["app"], "version": version, "build": build, "date": datetime.date.today().isoformat(),
              "notes": notes, "files": {n: {"kind": k, "size": sizes.get(n), "url": urls.get(n),
                                             "sha256": sha256(os.path.join(out, n))}
                                         for n, k in files.items() if k in ("zip", "dmg")},
              "tool": "Liftoff"}
    write_text(os.path.join(out, "latest.json"), json.dumps(latest, indent=1) + "\n")
    files["latest.json"] = "feed"
    order += ["latest.json"] + (["appcast.xml"] if "appcast.xml" in files else [])

    m = {"product": p["id"], "version": version, "build": build, "files": {n: {"kind": k} for n, k in files.items()},
         "upload_order": order, "zip": zip_name, "dmg": dmg_name, "notes_md": notes_md, "notes": notes,
         "urls": urls, "sizes": sizes, "built_at": time.time(), "notarized": products.paid(p), "runs_on": runs_on(app),
         "source_head": (stamp or "").split(":")[0],
         "changed": j.get("changed", []), "feed_url": host.feed_url() if products.sparkle(p) else "",
         "latest_url": host.latest_url()}
    state.save_manifest(p, m)
    shutil.rmtree(work, ignore_errors=True)
    phase("Built and ready to publish", 1.0)


# ------------------------------------------------------------------ publish, live, save

def job_publish(p, j, phase):
    m = state.staged(p, j["build"])
    if not m:
        raise Fail("Nothing to publish", "The built files for build %s aren't on this Mac any more. Build again." % j["build"])
    host = hosts.make(p)
    staged = state.staged_dir(p, m["build"])
    phase("Checking nobody published a newer release", 0.05)
    l_ver, l_build = host.last_release()
    if l_build and vtuple(l_build) > vtuple(m["build"]):
        raise Fail("A newer release is already out", "%s %s (build %s) was published from somewhere else while this one "
                   "was being built. Get the latest code (git pull), then start a new update." % (p["app"], l_ver, l_build))
    if not (l_build and str(l_build) == str(m["build"])):
        if host.tags_release and p["git"]["after"] == "push":
            save_code(p, m, phase)   # the release's tag must be the release's commit
        host.publish(staged, m, phase)
    m["published_at"] = time.time()
    state.save_manifest(p, m)
    state.record_release(p, m)
    log(p["id"], "published %s (%s)" % (m["version"], m["build"]))
    state.set_job(p, name="wait")
    job_wait(p, j, phase)


def job_wait(p, j, phase):
    m = state.staged(p, j["build"])
    host = hosts.make(p)
    if host.live:
        live_check(p, host, m, phase)
    m["live_at"] = time.time()
    state.save_manifest(p, m)
    state.record_release(p, m)
    if p["git"]["after"] != "none" and state.is_repo(p) and not m.get("saved_at"):
        state.set_job(p, name="save")
        save_code(p, m, phase)
    run_hook(p, "after_release", phase, {
        "SHIP_APP": p["app"], "SHIP_VERSION": m["version"], "SHIP_BUILD": str(m["build"]),
        "SHIP_FILES": staged_dir_str(p, m), "SHIP_ZIP_URL": m["urls"].get(m["zip"], ""),
        "SHIP_DMG_URL": m["urls"].get(m["dmg"] or "", ""), "SHIP_FEED_URL": m.get("feed_url", ""),
        "SHIP_NOTES": "\n".join(m.get("notes") or [])})
    state.prune_staged(p, m["build"])
    phase("Done", 1.0)


def staged_dir_str(p, m):
    return state.staged_dir(p, m["build"])


def live_check(p, host, m, phase):
    """Waits until the public URLs serve this release: latest.json, the appcast, and every file at its size."""
    deadline = time.time() + max(60, int(p["live_timeout"] or 600))
    where = host.describe()
    tries = 0
    problems = []
    while True:
        tries += 1
        problems = check_live_once(p, host, m)
        if not problems:
            phase("Live on %s" % where, 1.0)
            return
        print("Not live yet: " + "; ".join(problems), flush=True)
        if time.time() > deadline:
            break
        frac = min(0.95, 0.5 + tries * 0.02)
        phase("Waiting for %s to serve it (%s)" % (where, problems[0]), frac)
        time.sleep(10 if tries < 12 else 20)
    hint = ""
    if isinstance(host, hosts.GitSite):
        hint = ("\n\nIf the site has a build step (Astro, Next, Hugo, a build.mjs), check that it copies %s and %s into the "
                "built site, and that the change is committed. If the deploy failed, re-run it, then click Check Again."
                % (host.c.get("updates_dir"), host.c.get("downloads_dir") or host.c.get("updates_dir")))
    elif isinstance(host, hosts.S3):
        hint = "\n\nCheck that the bucket (or its custom domain) allows public reads of these files."
    raise Fail("Not live yet", "%s %s is published, but %s doesn't serve all of it yet:\n• %s%s"
               % (p["app"], m["version"], where, "\n• ".join(problems), hint), kind="notlive")


def check_live_once(p, host, m):
    problems = []
    url = m.get("latest_url") or host.latest_url()
    if url:
        st, body = net.fetch(url)
        if st != 200:
            problems.append("%s gives %s" % (url, st or "no answer"))
        else:
            try:
                b = str(json.loads(body.decode("utf-8", "replace")).get("build"))
            except ValueError:
                b = "?"
            if b != str(m["build"]):
                problems.append("latest.json still says build %s" % b)
    if m.get("feed_url"):
        st, body = net.fetch(m["feed_url"])
        if st != 200:
            problems.append("the appcast (%s) gives %s" % (m["feed_url"], st or "no answer"))
        elif sp.latest(body.decode("utf-8", "replace"))[1] != str(m["build"]):
            problems.append("the appcast doesn't list build %s yet" % m["build"])
    for name, info in m["files"].items():
        if info["kind"] not in ("zip", "dmg"):
            continue
        u = m["urls"].get(name)
        if not u:
            continue
        st, size = net.size(u)
        if st not in (200, 206):
            problems.append("%s gives %s" % (u, st or "no answer"))
        elif size is not None and size != m["sizes"].get(name):
            problems.append("%s is %d bytes, not %d" % (u, size, m["sizes"].get(name)))
    return problems


def save_code(p, m, phase):
    """Commit, tag, and (if the product says so) push."""
    pdir = products.project_dir(p)
    if not state.is_repo(p):
        return
    phase("Committing the code", 0.85)
    tag = products.tag_for(p, m["version"], m["build"])
    branch = git("symbolic-ref", "-q", "--short", "HEAD", cwd=pdir).stdout.strip()
    if not branch:
        raise Fail("Not on a branch", "The project isn't on a branch (detached HEAD), so the release can't be committed. "
                   "Switch to your main branch, then click Save Again.")
    notes = m.get("notes") or []
    msg = products.fill_name(p["git"]["message"] or "{app} {version}", p, m["version"], m["build"],
                             first_note=notes[0] if notes else "", notes_count=len(notes))
    msg = re.sub(r"[:\s-]+$", "", msg.splitlines()[0] if msg.strip() else "%s %s" % (p["app"], m["version"]))
    body = "\n".join("- " + n for n in m.get("notes") or [])
    full = msg + ("\n\n" + body if body else "") + "\n"
    if p["git"]["files"] == "all":
        git("add", "-A", cwd=pdir)
    else:
        files = [f for f in (m.get("changed") or []) if os.path.exists(os.path.join(pdir, f))]
        if p["notes"]["changelog"] and os.path.exists(products.changelog_path(p)):
            files.append(p["notes"]["changelog"])
        if files:
            git("add", "--", *files, cwd=pdir)
    if git("diff", "--cached", "--quiet", cwd=pdir).returncode != 0:
        import subprocess
        r = subprocess.run(["git", "commit", "-q", "-F", "-"], cwd=pdir, env=ENV, input=full, capture_output=True, text=True)
        if r.returncode != 0:
            raise Fail("Couldn't commit the code", (r.stderr or r.stdout).strip()[-400:] + "\n\nIf your commits must be "
                       "signed, check that signing works in Terminal (git commit -S), then click Save Again.")
    if not state.tag_exists(p, m["version"]):
        r = git("tag", "-a", tag, "-m", "%s %s" % (p["app"], m["version"]), cwd=pdir)
        if r.returncode != 0:
            raise Fail("Couldn't tag the release", r.stderr.strip()[-300:])
    if p["git"]["after"] == "push":
        remote = p["git"]["remote"] or "origin"
        phase("Pushing the code and the tag %s" % tag, 0.92)
        r = git("push", "-q", remote, branch, timeout=300, cwd=pdir)
        if r.returncode != 0:
            r2 = git("pull", "-q", "--rebase", "--autostash", remote, branch, timeout=300, cwd=pdir)
            r = git("push", "-q", remote, branch, timeout=300, cwd=pdir) if r2.returncode == 0 else r2
        if r.returncode != 0:
            msg = r.stderr.strip()
            hint = ("\n\nThe branch is protected: push the release commit to a branch and merge it with a pull request."
                    if re.search(r"protected branch|GH006|pre-receive hook declined", msg) else "")
            raise Fail("Code not pushed", "Pushing %s failed:\n%s%s\n\nThe release itself is out. Click Save Again "
                       "when it's fixed." % (branch, msg[-400:], hint))
        r = git("push", "-q", remote, "refs/tags/" + tag, timeout=120, cwd=pdir)
        if r.returncode != 0:
            raise Fail("Tag not pushed", r.stderr.strip()[-300:])
    m["saved_at"] = time.time()
    state.save_manifest(p, m)
    phase("Saved with the tag %s" % tag, 0.97)


def job_save(p, j, phase):
    m = state.staged(p, j["build"]) or {"version": j["version"], "build": j["build"], "notes": j.get("notes") or [],
                                         "changed": j.get("changed", []), "files": {}, "urls": {}}
    save_code(p, m, phase)
    if state.staged(p, j["build"]):
        state.save_manifest(p, m)


def job_pullback(p, j, phase):
    host = hosts.make(p)
    rel = state.releases(p)
    bad = next((r for r in rel if str(r["build"]) == str(j["build"])), None) or {"version": j["version"], "build": j["build"]}
    prev = [r for r in rel if vtuple(r["build"]) < vtuple(j["build"]) and not r.get("pulled_back")]
    appcast = None
    if products.sparkle(p):
        phase("Reading the appcast", 0.2)
        found, text = host.read_published("appcast.xml")
        if found:
            appcast = sp.without(text, j["build"])
    if prev:
        latest = {k: prev[-1].get(k) for k in ("version", "build")}
        latest.update(app=p["app"], files={n: {"kind": i["kind"], "url": prev[-1]["urls"].get(n), "size": prev[-1]["sizes"].get(n)}
                                            for n, i in prev[-1].get("files", {}).items() if i["kind"] in ("zip", "dmg")},
                      notes=prev[-1].get("notes", []), tool="Liftoff")
        when = prev[-1].get("published_at") or prev[-1].get("live_at")
        if when:
            latest["date"] = datetime.date.fromtimestamp(when).isoformat()
    else:
        v, b = sp.latest(appcast) if appcast else ("", "")
        latest = {"app": p["app"], "version": v, "build": b, "files": {}, "tool": "Liftoff"}
    phase("Taking %s out of the feed" % bad["version"], 0.4)
    host.pull_back(appcast, json.dumps(latest, indent=1) + "\n", bad, phase)
    bad["pulled_back"] = time.time()
    state.record_release(p, bad)
    m = state.staged(p, j["build"])
    if m:
        m["pulled_back"] = time.time()
        state.save_manifest(p, m)
    phase("Pulled back", 1.0)


def runs_on(app):
    """Which Macs the app runs on, from its main executable's architectures."""
    exe = os.path.join(app, "Contents", "MacOS", B.app_info(app).get("CFBundleExecutable") or "")
    r = run(["lipo", "-archs", exe], timeout=30)
    archs = set(r.stdout.split()) if r.returncode == 0 else set()
    if {"arm64", "x86_64"} <= archs:
        return "Apple silicon and Intel Macs"
    if "arm64" in archs:
        return "Apple silicon Macs only (no Intel build)"
    if "x86_64" in archs:
        return "Intel Macs, and Apple silicon through Rosetta"
    return ""
