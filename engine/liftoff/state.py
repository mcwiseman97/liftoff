"""Per-product state: the window's session, the background job, staged and published releases, and the
"situation": where a release stands, worked out from facts (the project, the host, git) rather than from a
saved step, so a failure anywhere can be fixed and picked up from the same point.
"""

import os
import shutil
import time

from .util import Fail, load, save, pid_alive, vtuple, is_build_number, git
from . import products, xcode, hosts


def _f(p, name):
    return os.path.join(products.state_dir(p["id"]), name)


# ------------------------------------------------------------------ session (what the window is doing)

def session(p):
    return load(_f(p, "session.json"))


def set_session(p, **changes):
    s = session(p)
    s.update(changes)
    save(_f(p, "session.json"), s)
    return s


def clear_session(p, keep=()):
    s = {k: v for k, v in session(p).items() if k in keep}
    save(_f(p, "session.json"), s)
    return s


# ------------------------------------------------------------------ the background job

def job(p):
    j = load(_f(p, "job.json"))
    if j.get("status") == "running" and not pid_alive(j.get("pid")) and time.time() - j.get("started", 0) > 5:
        j.update(status="failed", title="The step stopped unexpectedly", seen=False,
                 message="It may have been interrupted (the Mac restarted or the process was ended). Try it again: "
                         "Liftoff picks up from where it was.")
        save(_f(p, "job.json"), j)
    return j


def set_job(p, **changes):
    j = load(_f(p, "job.json"))
    j.update(changes)
    save(_f(p, "job.json"), j)
    return j


def new_job(p, j):
    save(_f(p, "job.json"), j)


# ------------------------------------------------------------------ staged and published releases

def staged_dir(p, build):
    return os.path.join(products.state_dir(p["id"]), "staged", str(build))


def staged(p, build):
    m = load(os.path.join(staged_dir(p, build), "manifest.json"), None)
    return m or None


def save_manifest(p, m):
    save(os.path.join(staged_dir(p, m["build"]), "manifest.json"), m)


def discard_staged(p, build):
    shutil.rmtree(staged_dir(p, build), ignore_errors=True)


def known_release(p):
    """[version, build] of the last release a full check saw, for screens drawn without one (a running job)."""
    return load(_f(p, "known.json")).get("last") or []


def set_known_release(p, version, build):
    if known_release(p) != [version, str(build)]:
        save(_f(p, "known.json"), {"last": [version, str(build)]})


def releases(p):
    return load(_f(p, "releases.json"), [])


def record_release(p, m):
    rel = [r for r in releases(p) if str(r.get("build")) != str(m["build"])]
    rel.append({k: v for k, v in m.items() if k not in ("upload_order",)})
    rel.sort(key=lambda r: vtuple(r.get("build")))
    save(_f(p, "releases.json"), rel[-50:])


def forget_release(p, build):
    save(_f(p, "releases.json"), [r for r in releases(p) if str(r.get("build")) != str(build)])


def prune_staged(p, keep_build):
    """Staged folders of releases that are out (other than the newest) aren't needed."""
    root = os.path.join(products.state_dir(p["id"]), "staged")
    for b in os.listdir(root) if os.path.isdir(root) else []:
        m = staged(p, b)
        if b != str(keep_build) and (not m or m.get("live_at") or m.get("pulled_back")):
            shutil.rmtree(os.path.join(root, b), ignore_errors=True)


# ------------------------------------------------------------------ git facts for the project

def tag_exists(p, version):
    return git("rev-parse", "-q", "--verify", "refs/tags/" + products.tag_for(p, version),
               cwd=products.project_dir(p)).returncode == 0


def is_repo(p):
    return git("rev-parse", "--git-dir", cwd=products.project_dir(p)).returncode == 0


# ------------------------------------------------------------------ the situation

def situation(p, host=None, offline_ok=False):
    """A dict: p_ver, p_build (the project), l_ver, l_build (the newest published release), case, staged.

    case: started   the project's build is above the last release and nothing is built for it
          staged    built and waiting to be published
          published published but not live yet (or the live check hasn't passed)
          unsaved   live, but the code isn't committed/tagged as the product wants
          released  everything for the last release is done
    """
    host = host or hosts.make(p)
    s = xcode.settings(p)
    p_ver, p_build = xcode.versions(p, s)
    if not is_build_number(p_build):
        raise Fail("Odd build number", "The project's build number is \"%s\". Set it to a whole number in Xcode (target › "
                   "General › Identity › Build), then click Check Again." % p_build)
    if isinstance(host, hosts.GitSite):
        host.sync()
    try:
        l_ver, l_build = host.last_release()
    except Fail:
        if not offline_ok:
            raise
        l_ver, l_build = "", ""
    # Releases Liftoff made itself count too (e.g. after switching hosts, the new host has no history yet).
    rec = [r for r in releases(p) if r.get("live_at") and not r.get("pulled_back")]
    if rec and (not l_build or vtuple(rec[-1]["build"]) > vtuple(l_build)):
        l_ver, l_build = rec[-1]["version"], str(rec[-1]["build"])
    out = dict(p_ver=p_ver, p_build=p_build, l_ver=l_ver, l_build=l_build, settings_team=s.get("DEVELOPMENT_TEAM", ""))
    m = staged(p, p_build)
    out["staged"] = m
    if l_build and vtuple(p_build) < vtuple(l_build):
        raise Fail("This Mac's code is older than the last release",
                   "%s %s (build %s) is already published, but this project is at build %s. Get the latest code first "
                   "(git pull), then click Check Again." % (p["app"], l_ver, l_build, p_build))
    if m and m.get("published_at") and not m.get("live_at") and l_build != p_build:
        out["case"] = "published"
    elif m and not m.get("published_at") and l_build != p_build:
        out["case"] = "staged"
    elif l_build == p_build:
        if m and not m.get("live_at") and host.live:
            out["case"] = "published"   # the host has it; the live check hasn't passed yet
        elif needs_save(p, p_ver, m):
            out["case"] = "unsaved"
        else:
            out["case"] = "released"
    else:
        out["case"] = "started"
    return out


def needs_save(p, version, m):
    if p["git"]["after"] == "none" or not is_repo(p):
        return False
    if m and m.get("saved_at"):
        return False
    return not tag_exists(p, version)
