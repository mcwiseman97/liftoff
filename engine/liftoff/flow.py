"""A product's release window: check this Mac → version → notes → build → publish → live → save.

check() works out the screen from facts (jobs, checks, the situation); act() handles a button. Buttons on a
screen are mapped to action names in the session, so the window only ever says "bPrimary was clicked".
"""

import subprocess
import time

from .util import Fail, run, log, short, read_text, TEST, vtuple
from . import icons, products, state, checks, hosts, versions, changelog, notes as notesmod, jobs, selfupdate

CHECK_CACHE = 300


# ------------------------------------------------------------------ screen helpers

def steps_for(p):
    host = hosts.make(p)
    out = [("check", "Check this Mac"), ("version", "Version"), ("notes", "Release notes"),
           ("build", "Build, sign, notarize" if products.paid(p) else "Build and sign")]
    if p["host"]["kind"] != "none":
        out.append(("publish", "Publish to " + short_host(p)))
    if host.live:
        out.append(("live", "Live"))
    if p["git"]["after"] != "none" and not (hosts.make(p).tags_release and p["git"]["after"] == "push"):
        out.append(("save", "Commit and tag" if p["git"]["after"] == "tag" else "Save code"))
    return out


def short_host(p):
    if p["host"]["kind"] == "forgejo":
        return hosts.host_name(hosts.make(p).server()) or "Forgejo"
    return {"git-site": "your website", "github": "GitHub", "gitlab": "GitLab", "s3": "S3",
            "folder": "the folder"}.get(p["host"]["kind"], "")


def marks(p, current, st="now", metas=None):
    out = []
    seen = False
    for key, title in steps_for(p):
        if key == current:
            out.append({"title": title, "state": st, "meta": (metas or {}).get(key, "")})
            seen = True
        else:
            out.append({"title": title, "state": "todo" if seen else "done", "meta": (metas or {}).get(key, "")})
    return out


def all_done(p, metas=None):
    return [{"title": t, "state": "done", "meta": (metas or {}).get(k, "")} for k, t in steps_for(p)]


def screen(p, sit=None, buttons=None, **kw):
    """Builds a screen and remembers what its buttons mean."""
    known = [] if sit else state.known_release(p)   # no situation (a running job): the last one seen
    sit = sit or {}
    sub = "No release yet"
    if sit.get("l_ver"):
        sub = "Last release %s (build %s)" % (sit["l_ver"], sit["l_build"])
        state.set_known_release(p, sit["l_ver"], sit["l_build"])
    elif known:
        sub = "Last release %s (build %s)" % tuple(known)
    m = sit.get("staged")
    if m and not m.get("published_at") and sit.get("case") == "staged":
        sub = "%s %s (build %s) is built, not published" % (p["app"], m["version"], m["build"])
    if TEST:
        sub = "TEST MODE · " + sub
    upd = selfupdate.available()
    sc = {"ctx": p["id"], "header": p["name"], "sub": sub, "test": bool(TEST), "appicon": icons.path(p),
          "update": ("Liftoff %s available" % upd["version"]) if upd else ""}
    sc.update(kw)
    labels, acts = {}, {}
    for slot, (label, action) in (buttons or {}).items():
        labels[slot] = label
        acts[slot] = action
    if upd:
        acts["hUpdate"] = "update_self"
    sc["buttons"] = labels
    ses = state.session(p)
    choices = [c.get("value") for c in kw.get("choices") or []]
    # A new number only when the buttons or choices change, so progress redraws don't swallow a click (like Stop).
    serial = int(ses.get("serial") or 0)
    if not serial or ses.get("buttons") != acts or ses.get("choices") != choices or ses.get("screen") != kw.get("title"):
        serial += 1
    sc["ctx"] = "%s@%d" % (p["id"], serial)
    state.set_session(p, buttons=acts, choices=choices, serial=serial, screen=kw.get("title"))
    return sc


def extra_buttons(actions, start=("b1", "b2", "b3")):
    return {slot: (label, act) for slot, (label, act) in zip(start, actions)}


def tail(path, n=40):
    lines = read_text(path).splitlines()
    return "\n".join(lines[-n:])


# ------------------------------------------------------------------ check: what to show

def check(p, force=False):
    try:
        products.validate(p)
    except Fail as f:
        return problem(p, f)
    j = state.job(p)
    if j.get("status") == "running":
        return show_job(p, j)
    if j.get("status") == "failed" and not j.get("seen"):
        return job_problem(p, j)
    ses = state.session(p)
    if force or time.time() - ses.get("checked_at", 0) > CHECK_CACHE or not ses.get("checks_ok"):
        results = checks.run_checks(p, stop_at_first=True)
        bad = checks.first_problem(results)
        if bad:
            state.set_session(p, checks_ok=False)
            return check_problem(p, bad, results)
        state.set_session(p, checks_ok=True, checked_at=time.time(), warnings=[c for c in results if not c["ok"]])
        ses = state.session(p)
    later = set(ses.get("later") or [])
    for c in ses.get("warnings") or []:
        if c["id"] not in later and not checks.flags(p).get({"backup": "key_backup", "finder": "finder_ok",
                                                                               "site-build": "site_build_ok"}.get(c["id"], "-")):
            return warn_screen(p, c)
    try:
        sit = state.situation(p)
    except Fail as f:
        return problem(p, f)
    if j.get("status") == "ok" and not j.get("seen"):
        state.set_job(p, seen=True)
        if j.get("name") == "build" and sit["case"] == "staged":
            return show_staged(p, sit, fresh=True)
        if j.get("name") in ("publish", "wait", "save") and sit["case"] in ("released", "unsaved"):
            return show_done(p, sit)
        if j.get("name") == "pullback":
            return screen(p, sit, icon="arrow.uturn.backward.circle.fill", tone="orange", title="Pulled back",
                          body="%s %s is out of the feed. People who already installed it keep it; everyone else is offered "
                               "%s again. Fix the problem and release a new version (its build number must be higher)."
                               % (p["app"], j.get("version"), sit.get("l_ver") or "the release before it"),
                          steps=all_done(p), buttons={"bPrimary": ("New Update", "new_update"), "bLeft": ("Close", "close")})
    case = sit["case"]
    if case == "staged":
        return show_staged(p, sit)
    if case == "published":
        return screen(p, sit, icon="globe", tone="orange", title="Published, not live yet",
                      body="%s %s is published, but Liftoff hasn't seen %s serve it yet." % (p["app"], sit["p_ver"], hosts.make(p).describe()),
                      steps=marks(p, "live", "wait"),
                      buttons={"bPrimary": ("Check Again", "wait"), "bLeft": ("Close", "close")})
    if case == "unsaved" and ses.get("skip_save") != sit["l_ver"]:
        return screen(p, sit, icon="externaldrive.fill.badge.checkmark", title="Save the code for %s" % sit["l_ver"],
                      body="%s %s is out. Its code isn't committed and tagged yet (%s)."
                           % (p["app"], sit["l_ver"], products.tag_for(p, sit["l_ver"])),
                      steps=marks(p, "save"), buttons={"bPrimary": ("Save Code", "save"), "bLeft": ("Not Now", "skip_save")})
    if case == "started":
        m = sit.get("staged")
        if not sit["l_build"] and not m and ses.get("stage") not in ("notes", "review"):
            return choose(p, sit)      # the first release: start from what the project says
        if m and m.get("pulled_back"):
            return choose(p, sit, base=(sit["l_ver"], sit["l_build"]))
        if ses.get("stage") in ("notes", "review") and ses.get("version") == sit["p_ver"]:
            return notes_screen(p, sit) if ses["stage"] == "notes" else review(p, sit)
        return screen(p, sit, icon="arrow.clockwise.circle.fill", title="%s %s isn't released yet" % (p["app"], sit["p_ver"]),
                      body="The project is set to %s (build %s), above the last release%s. Carry on with this version, or "
                           "choose another." % (sit["p_ver"], sit["p_build"],
                                                 " (%s)" % sit["l_ver"] if sit["l_ver"] else ""),
                      steps=marks(p, "version"),
                      buttons={"bPrimary": ("Continue with %s" % sit["p_ver"], "continue"), "b3": ("Choose Another", "start_over"),
                               "bLeft": ("Settings", "settings")})
    # released
    if ses.get("stage") in ("choose", "notes", "review") and ses.get("base_build") == sit["l_build"] and ses.get("version"):
        return {"choose": choose, "notes": notes_screen, "review": review}[ses["stage"]](p, sit)
    if sit["l_build"] and not notesmod.changed_files(p, notesmod.base_ref(p, sit["l_ver"])) and ses.get("stage") != "anyway":
        return show_latest(p, sit)
    return choose(p, sit)


# ------------------------------------------------------------------ problems

def problem(p, f, steps=None, sit=None):
    acts = [(label, a) for label, a in f.actions][:3]
    b = extra_buttons(acts)
    b["bPrimary"] = ("Check Again", "recheck")
    b["bLeft"] = ("Export Diagnostics", "diagnostics")
    state.set_session(p, checks_ok=False)
    return screen(p, sit, icon="exclamationmark.triangle.fill", tone="red", title=f.title, body=f.message,
                  steps=steps or marks(p, "check", "fail"), buttons=b)


def check_problem(p, c, results):
    lines = []
    for r in results:
        lines.append("%s  %s" % ("✓" if r["ok"] else ("✗" if r["severity"] == "block" else "!"), r["title"]))
    b = extra_buttons(c["actions"][:3])
    b["bPrimary"] = ("Check Again", "recheck")
    b["bLeft"] = ("Export Diagnostics", "diagnostics")
    passed = sum(1 for r in results if r["ok"])
    return screen(p, None, icon="stethoscope", tone="red", title=c["title"], body=c["message"],
                  steps=marks(p, "check", "fail"), log="\n".join(lines),
                  status="Setup: %d checked, %d to fix" % (passed, 1), buttons=b)


def warn_screen(p, c):
    b = extra_buttons(c["actions"][:2])
    b["bPrimary"] = ("Later", "later:" + c["id"])
    return screen(p, None, icon="exclamationmark.circle.fill", tone="orange", title=c["title"], body=c["message"],
                  steps=marks(p, "check"), status="This doesn't stop a release, but it's worth doing.", buttons=b)


def job_problem(p, j):
    name = j.get("name")
    key = {"build": "build", "publish": "publish", "wait": "live", "save": "save", "pullback": "publish"}.get(name, "check")
    retry = {"build": ("Build Again", "build_again"), "publish": ("Publish Again", "publish"), "wait": ("Check Again", "wait"),
             "save": ("Save Again", "save"), "pullback": ("Try Again", "pullback_yes")}.get(name, ("Check Again", "recheck"))
    acts = [(label, a) for label, a in (j.get("actions") or [])][:2]
    b = extra_buttons(acts, ("b1", "b2"))
    b["b3"] = ("Show Log", "log")
    b["bPrimary"] = retry
    b["bLeft"] = ("Dismiss", "dismiss")
    st = "wait" if j.get("kind") == "notlive" else "fail"
    if j.get("kind") == "stopped":
        b["bPrimary"] = ("Continue", "dismiss")
    return screen(p, None, icon="exclamationmark.triangle.fill", tone="orange" if st == "wait" else "red",
                  title=j.get("title", "It stopped"), body=j.get("message", ""), steps=marks(p, key, st),
                  log=tail(jobs.log_path(p), 12), buttons=b)


# ------------------------------------------------------------------ version and notes

def suggestions(p, sit, base):
    """The version to bump from and the next build: above every release ever made, pulled-back ones included
    (people who installed a pulled-back version should still see the next one as newer)."""
    l_ver, l_build = base
    cur_v = l_ver or sit["p_ver"]
    top_build = l_build
    for r in state.releases(p):
        if vtuple(r.get("version")) > vtuple(cur_v):
            cur_v = r["version"]
        if vtuple(r.get("build")) > vtuple(top_build or "0"):
            top_build = str(r["build"])
    build = versions.next_build(p, sit["p_build"], top_build)
    return cur_v, build


def choose(p, sit, base=None, kind=None, fields=None, note=""):
    ses = state.session(p)
    base = base or (sit["l_ver"], sit["l_build"])
    picked = kind
    kind = kind or ses.get("kind") or "patch"
    cur_v, build = suggestions(p, sit, base)
    first = not sit["l_build"]
    if first:
        cur_v = sit["p_ver"] or "1.0.0"
    style = p["version"]["style"]
    version = cur_v if first and not picked else versions.next_version(p, cur_v, kind)
    if fields and fields[0].strip():
        version, build = fields[0].strip(), (fields[1].strip() or build)
    if first and not (fields and fields[1].strip()):
        build = sit["p_build"] if vtuple(sit["p_build"]) > (0,) else build
    state.set_session(p, stage="choose", kind=kind, base_ver=base[0], base_build=base[1])
    choices = []
    if style == "semver":
        choices = [{"title": t, "detail": d.replace("1.4.1", cur_v or "1.0.0").split(" → ")[0] + " → " +
                    versions.next_version(p, cur_v or "1.0.0", k), "value": k, "selected": k == kind}
                   for k, t, d in versions.KINDS]
        if first and not picked:
            for c in choices:
                c["selected"] = False
    body = ("The first release with Liftoff: release the project's version as it is, or pick a kind of update. " if first else
            "What kind of update is this? The version and build are filled in; change them if you like. ")
    body += "The build number must be higher than the last release's%s." % (" (%s)" % sit["l_build"] if sit["l_build"] else "")
    return screen(p, sit, icon="slider.horizontal.3", title="New %s update" % p["app"], body=body,
                  steps=marks(p, "version"), choices=choices,
                  fields=[{"label": "Version", "value": version, "placeholder": "1.0.0"},
                          {"label": "Build", "value": str(build), "placeholder": "1"}],
                  status=note, status_tone="red" if note else "secondary",
                  buttons={"bPrimary": ("Next", "to_notes"), "bLeft": ("Settings", "settings")})


def notes_screen(p, sit, note="", tone="secondary", text=None):
    ses = state.session(p)
    lines = ses.get("notes") or []
    if text is None:
        text = "\n".join("- " + l for l in lines)
    state.set_session(p, stage="notes")
    src = p["notes"]["source"]
    b = {"bPrimary": ("Next", "to_review"), "bLeft": ("Back", "to_choose")}
    if src == "claude":
        b["b2"] = ("Draft with Claude", "draft_claude")
        b["b1"] = ("From Commits", "draft_commits")
    elif src == "commits":
        b["b2"] = ("From Commits", "draft_commits")
    body = ("What's new in %s %s, for the people who use it: one line each. " % (p["app"], ses.get("version")))
    if src == "claude":
        body += "Draft with Claude sends this release's commit messages and code changes to Anthropic through Claude Code."
    if p["notes"]["changelog"]:
        body += " They go into %s." % p["notes"]["changelog"]
    return screen(p, sit, icon="text.badge.plus", title="Release notes", body=body.strip(), notes=text,
                  steps=marks(p, "notes", metas={"version": "%s (build %s)" % (ses.get("version"), ses.get("build"))}),
                  status=note, status_tone=tone, buttons=b)


def review(p, sit, note=""):
    ses = state.session(p)
    state.set_session(p, stage="review")
    host = hosts.make(p)
    lines = ["%s %s (build %s)" % (p["app"], ses.get("version"), ses.get("build"))]
    lines.append("• Build with %s" % p["project"]["command"] if products.built_by_command(p) else
                 "• Build the %s scheme in %s" % (p["project"]["scheme"], p["project"]["configuration"]))
    lines.append("• Sign with Developer ID (%s) and notarize" % ("Xcode's export" if p["account"]["signing"] == "xcode" else "your certificate")
                 if products.paid(p) else "• Sign ad hoc (no Developer ID)")
    pk = ["a zip%s" % (" for Sparkle" if products.sparkle(p) else "")]
    if p["packages"]["dmg"] != "none":
        pk.append("a %s disk image" % p["packages"]["dmg"])
    lines.append("• Make " + " and ".join(pk) + ((" and the appcast" if products.sparkle(p) else "")))
    if p["host"]["kind"] != "none":
        lines.append("• %s %s" % ("Ask before publishing to" if p["confirm_publish"] else "Then publish to", host.describe()))
    if p["git"]["after"] != "none":
        lines.append("• %s with the tag %s" % ({"push": "Commit, tag, and push", "tag": "Commit and tag"}[p["git"]["after"]],
                                               products.tag_for(p, ses.get("version"))))
    if p["hooks"]["before_build"]:
        lines.append("• First run: %s" % p["hooks"]["before_build"])
    body = "\n".join(lines) + "\n\nNotes:\n" + "\n".join("- " + n for n in ses.get("notes") or [])
    return screen(p, sit, icon="hammer.fill", title="Ready to build", body=body,
                  steps=marks(p, "build", metas={"version": "%s (build %s)" % (ses.get("version"), ses.get("build")),
                                                 "notes": "%d line%s" % (len(ses.get("notes") or []), "" if len(ses.get("notes") or []) == 1 else "s")}),
                  status=note or "Building takes a few minutes%s; it keeps going if you close this window." %
                  (" (Apple's notarization usually 2–10 more)" if products.paid(p) else ""),
                  buttons={"bPrimary": ("Build", "build"), "bLeft": ("Back", "to_notes_back")})


# ------------------------------------------------------------------ jobs and results

JOB_TITLES = {"build": "Building %s %s", "publish": "Publishing %s %s", "wait": "Waiting for %s %s to go live",
              "save": "Saving the code for %s %s", "pullback": "Pulling back %s %s"}


def show_job(p, j):
    key = {"build": "build", "publish": "publish", "wait": "live", "save": "save", "pullback": "publish"}.get(j.get("name"), "build")
    elapsed = int(time.time() - j.get("started", time.time()))
    return screen(p, None, icon="hammer.fill" if key == "build" else "paperplane.fill",
                  title=JOB_TITLES.get(j.get("name"), "%s %s") % (p["app"], j.get("version", "")),
                  body=j.get("phase", ""), steps=marks(p, key, "wait"), log=tail(jobs.log_path(p)),
                  progress=j.get("fraction", 0.05), status="%d:%02d · keeps going if you close this window" % (elapsed // 60, elapsed % 60),
                  buttons={"bLeft": ("Stop", "stop")}, pulse=1)


def show_staged(p, sit, fresh=False):
    m = sit["staged"]
    host = hosts.make(p)
    files = "\n".join("• %s (%s)" % (n, human(m["sizes"].get(n, 0))) for n, i in m["files"].items() if i["kind"] in ("zip", "dmg"))
    checks_line = ("Signed with Developer ID, notarized, and stapled." if m.get("notarized") and not TEST.get("SKIP_NOTARIZE")
                   else "Signed ad hoc (no Developer ID)." if not products.paid(p) else "Signed (notarization skipped in test mode).")
    if p["host"]["kind"] == "none":
        return screen(p, sit, icon="shippingbox.fill", tone="green", title="%s %s is built" % (p["app"], m["version"]),
                      body="%s\n%s\n\nThe files are on this Mac; this product doesn't publish anywhere." % (files, checks_line),
                      steps=all_done(p), buttons={"bPrimary": ("Show Files", "reveal_staged"), "b3": ("Mark as Released", "publish"),
                                                  "bLeft": ("Close", "close")})
    if not p["confirm_publish"] and fresh:
        jobs.start(p, "publish", version=m["version"], build=m["build"])
        return show_job(p, state.job(p))
    who = ("everyone using %s gets it on their next update check" % p["app"] if products.sparkle(p)
           else "people can download it from there")
    later = commits_since_build(p, m)
    if later:
        return screen(p, sit, icon="exclamationmark.triangle.fill", tone="orange",
                      title="The code changed after this build",
                      body="%d commit%s landed after %s %s was built, latest: \"%s\". The app doesn't have %s, but the "
                           "release's tag would. Build again so the app matches the code, or publish this build as it is."
                           % (len(later), "" if len(later) == 1 else "s", p["app"], m["version"], later[0][:90],
                              "it" if len(later) == 1 else "them"),
                      steps=marks(p, "publish"), buttons={"bPrimary": ("Build Again", "rebuild"),
                                                          "b2": ("Publish Anyway", "publish_anyway"),
                                                          "bLeft": ("Close", "close")})
    runs = ("\nRuns on %s." % m["runs_on"]) if m.get("runs_on") else ""
    return screen(p, sit, icon="paperplane.fill", title="Publish %s %s?" % (p["app"], m["version"]),
                  body="%s\n%s%s\n\nPublishing puts it on %s, and %s."
                       % (files, checks_line, runs, host.describe(), who),
                  steps=marks(p, "publish"), buttons={"bPrimary": ("Publish", "publish"), "b3": ("Show Files", "reveal_staged"),
                                                      "b2": ("Discard Build", "discard"), "bLeft": ("Close", "close")})


def commits_since_build(p, m):
    """Subjects of commits made after the staged build (newest first), unless they're Liftoff's own."""
    head = m.get("source_head")
    if not head or state.session(p).get("publish_anyway") == m.get("build"):
        return []
    r = run(["git", "log", "--format=%s", "%s..HEAD" % head], cwd=products.project_dir(p), timeout=30)
    return [s for s in r.stdout.splitlines() if s.strip()] if r.returncode == 0 else []


def show_done(p, sit):
    host = hosts.make(p)
    m = state.staged(p, sit["l_build"]) or {}
    where = host.describe()
    body = "%s %s is out on %s." % (p["app"], sit["l_ver"], where)
    if m.get("urls"):
        links = [u for n, u in m["urls"].items() if m["files"].get(n, {}).get("kind") in ("zip", "dmg")]
        body += "\n\n" + "\n".join(links)
    if m.get("saved_at"):
        body += "\n\nThe code is saved with the tag %s." % products.tag_for(p, sit["l_ver"])
    b = {"bPrimary": ("Done", "close"), "bLeft": ("Pull Back…", "pullback")}
    dl = next((u for n, u in (m.get("urls") or {}).items() if m["files"].get(n, {}).get("kind") == "dmg"), "")
    if dl:
        b["b3"] = ("Copy Download Link", "copy:" + dl)
    return screen(p, sit, icon="checkmark.seal.fill", tone="green", title="%s %s is live" % (p["app"], sit["l_ver"]),
                  body=body, steps=all_done(p), buttons=b)


def show_latest(p, sit):
    return screen(p, sit, icon="checkmark.seal", tone="green", title="%s %s is the latest" % (p["app"], sit["l_ver"]),
                  body="Nothing in the project has changed since %s %s (build %s) was released." % (p["app"], sit["l_ver"], sit["l_build"]),
                  steps=all_done(p),
                  buttons={"bPrimary": ("Release Anyway", "anyway"), "b3": ("Settings", "settings"),
                           "b2": ("Pull Back %s…" % sit["l_ver"], "pullback"), "bLeft": ("Close", "close")})


def human(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "bytes" else "%.1f %s" % (n, unit)
        n /= 1024.0


# ------------------------------------------------------------------ buttons

def act(p, slot, fields, notes_text, serial=""):
    ses = state.session(p)
    if serial and serial != str(ses.get("serial") or ""):
        # The window still showed an older screen: show the current one instead of running its button.
        log(p["id"], "click on an old screen (%s, now %s) ignored" % (serial, ses.get("serial")))
        return check(p)
    if slot.startswith("c") and slot[1:].isdigit():
        values = ses.get("choices") or []
        i = int(slot[1:])
        if i < len(values) and ses.get("stage") == "choose":
            sit = state.situation(p, offline_ok=True)
            return choose(p, sit, kind=values[i], fields=None)
        return check(p)
    action = (ses.get("buttons") or {}).get(slot, "")
    log(p["id"], "button %s → %s (stage %s)" % (slot, action, ses.get("stage")))
    return do(p, action, fields, notes_text)


def side_effect(action):
    """copy:, open:, reveal: buttons. True if handled."""
    if action.startswith("copy:"):
        subprocess.run(["pbcopy"], input=action[5:], text=True)
        return True
    if action.startswith("open:"):
        run(["open", action[5:]])
        return True
    if action.startswith("reveal:"):
        run(["open", "-R", action[7:]])
        return True
    return False


def do(p, action, fields, notes_text):
    if side_effect(action):
        msg = "Copied. Paste it into Terminal and press Return." if action.startswith("copy:") else ""
        return {"update": {"ids": {"status": {"text": msg, "colour": "systemGreenColor"}}}} if msg else None
    if action in ("", "recheck"):
        return check(p, force=action == "recheck")
    if action == "close":
        return {"finish": {}}
    if action == "settings":
        from . import wizard
        return wizard.start_edit(p)
    if action == "diagnostics":
        from . import diagnostics
        path = diagnostics.export(p)
        run(["open", "-R", path])
        return {"update": {"ids": {"status": {"text": "Saved %s (email addresses, keys, and tokens removed)." % short(path),
                                              "colour": "systemGreenColor"}}}}
    if action == "update_self":
        return selfupdate.install()
    if action == "log":
        run(["open", "-a", "Console", jobs.log_path(p)]) if False else run(["open", "-t", jobs.log_path(p)])
        return None
    if action == "stop":
        jobs.stop(p)
        return check(p)
    if action == "dismiss":
        state.set_job(p, seen=True)
        return check(p)
    if action.startswith("later:"):
        later = set(state.session(p).get("later") or [])
        later.add(action[6:])
        state.set_session(p, later=sorted(later))
        return check(p)
    if action == "ack_free":
        checks.set_flag(p, "free_ack")
        return check(p, force=True)
    if action == "ack_site_build":
        checks.set_flag(p, "site_build_ok")
        return check(p)
    if action == "ack_backup":
        checks.set_flag(p, "key_backup")
        return check(p)
    if action == "ask_finder":
        ok = checks.ask_finder(p)
        if not ok:
            return {"update": {"ids": {"status": {"text": "Finder access isn't allowed. Turn it on in System Settings › Privacy "
                                                          "& Security › Automation › Alfred › Finder.", "colour": "systemRedColor"}}}}
        return check(p)
    if action == "skip_save":
        sit = state.situation(p, offline_ok=True)
        state.set_session(p, skip_save=sit["l_ver"])
        return check(p)

    sit = state.situation(p, offline_ok=True)
    ses = state.session(p)

    if action in ("anyway", "new_update"):
        state.set_session(p, stage="anyway")
        return choose(p, sit)
    if action == "start_over":
        return choose(p, sit, base=(sit["l_ver"], sit["l_build"]))
    if action == "continue":
        state.set_session(p, version=sit["p_ver"], build=sit["p_build"], base_ver=sit["l_ver"], base_build=sit["l_build"],
                          notes=changelog.entry(p, sit["p_ver"]) or ses.get("notes") or [])
        return notes_screen(p, sit)
    if action == "to_choose":
        state.set_session(p, notes=changelog.clean(notes_text))
        return choose(p, sit, fields=[ses.get("version", ""), ses.get("build", "")])
    if action == "to_notes":
        version, build = (fields + ["", ""])[0].strip(), (fields + ["", ""])[1].strip()
        try:
            versions.check_numbers(version, build, ses.get("base_ver"), sit["l_build"])
        except Fail as f:
            return choose(p, sit, base=(ses.get("base_ver") or sit["l_ver"], ses.get("base_build") or sit["l_build"]),
                          fields=fields, note=f.message)
        existing = ses.get("notes") if ses.get("version") == version else None
        notes_list = existing or changelog.entry(p, version) or []
        state.set_session(p, version=version, build=build, notes=notes_list)
        return notes_screen(p, sit)
    if action in ("draft_claude", "draft_commits"):
        typed = changelog.clean(notes_text)
        base = notesmod.base_ref(p, sit["l_ver"])
        ok, result = (notesmod.claude_draft(p, ses.get("version"), ses.get("kind"), base) if action == "draft_claude"
                      else notesmod.commits_draft(p, base))
        if not ok:
            return notes_screen(p, sit, note=result, tone="red", text=notes_text)
        lines = typed + [l for l in result if l not in typed] if typed else result
        state.set_session(p, notes=lines)
        return notes_screen(p, sit, note="A draft: edit it as you like." if not typed else "Added the draft under your lines.")
    if action == "to_review":
        lines = changelog.clean(notes_text)
        if not lines:
            return notes_screen(p, sit, note="Write at least one line.", tone="red", text=notes_text)
        state.set_session(p, notes=lines)
        return review(p, sit)
    if action == "to_notes_back":
        return notes_screen(p, sit)
    if action in ("build", "build_again"):
        return begin_build(p, sit)
    if action == "publish":
        m = sit.get("staged") or state.staged(p, sit["p_build"])
        if not m:
            return check(p)
        if p["host"]["kind"] == "none":
            m["published_at"] = m["live_at"] = time.time()
            state.save_manifest(p, m)
            state.record_release(p, m)
            jobs.start(p, "wait", version=m["version"], build=m["build"])
            return show_job(p, state.job(p))
        jobs.start(p, "publish", version=m["version"], build=m["build"])
        return show_job(p, state.job(p))
    if action == "wait":
        m = sit.get("staged") or state.staged(p, sit["l_build"] or sit["p_build"])
        if not m:
            return check(p)
        jobs.start(p, "wait", version=m["version"], build=m["build"])
        return show_job(p, state.job(p))
    if action == "save":
        m = state.staged(p, sit["l_build"]) or {}
        jobs.start(p, "save", version=sit["l_ver"], build=sit["l_build"], notes=m.get("notes") or changelog.entry(p, sit["l_ver"]) or [],
                   changed=m.get("changed") or [])
        return show_job(p, state.job(p))
    if action == "reveal_staged":
        m = sit.get("staged")
        if m:
            run(["open", state.staged_dir(p, m["build"])])
        return None
    if action == "publish_anyway":
        m = sit.get("staged")
        state.set_session(p, publish_anyway=m["build"] if m else "")
        return show_staged(p, sit) if m else check(p)
    if action == "rebuild":
        m = sit.get("staged")
        if m:
            state.discard_staged(p, m["build"])
        log(p["id"], "building %s again: the code changed after the build" % (m or {}).get("version"))
        return begin_build(p, state.situation(p, offline_ok=True))
    if action == "discard":
        m = sit.get("staged")
        if m:
            state.discard_staged(p, m["build"])
        state.set_session(p, stage="notes")
        return check(p)
    if action == "pullback":
        v, b = sit["l_ver"], sit["l_build"]
        return screen(p, sit, icon="arrow.uturn.backward.circle.fill", tone="red", title="Pull back %s %s?" % (p["app"], v),
                      body="This takes %s (build %s) out of the update feed and latest.json, so no one else is offered it. "
                           "People who already installed it keep it until you release a newer version.\n\n"
                           "Use it for a release that's broken; then fix it and release a new version.%s" % (v, b,
                           "\n\nGitLab has no draft releases, so its release is deleted (the tag stays)."
                           if p["host"]["kind"] == "gitlab" else ""),
                      steps=all_done(p), buttons={"bPrimary": ("Pull Back", "pullback_yes"), "bLeft": ("Cancel", "recheck")})
    if action == "pullback_yes":
        jobs.start(p, "pullback", version=sit["l_ver"], build=sit["l_build"])
        return show_job(p, state.job(p))
    return check(p)


def begin_build(p, sit):
    ses = state.session(p)
    version, build, notes_list = ses.get("version"), str(ses.get("build")), ses.get("notes") or []
    if not version or not build:
        return check(p)
    try:
        versions.check_numbers(version, build, sit["l_ver"], sit["l_build"])
        changed = list(ses.get("changed") or [])
        if (sit["p_ver"], sit["p_build"]) != (version, build):
            changed = sorted(set(changed + versions.write(p, version, build)))
        if notes_list and p["notes"]["changelog"]:
            changelog.set_entry(p, version, build, notes_list)
        state.set_session(p, changed=changed, stage="building")
    except Fail as f:
        return problem(p, f, steps=marks(p, "build", "fail"), sit=sit)
    host = hosts.make(p)
    jobs.start(p, "build", version=version, build=build, notes=notes_list, kind=ses.get("kind"), changed=changed,
               link=host.c.get("updates_url", "") if hasattr(host, "c") else "")
    return show_job(p, state.job(p))
