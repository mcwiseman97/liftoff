"""Long steps (build, publish, live check, save, pull back) run as a detached process, so closing the Alfred
window never stops them and opening it again shows where they are. One job per product at a time: a lock file
keeps a second window (or a second Mac sharing the state folder) from starting another.
"""

import fcntl
import os
import shutil
import signal
import subprocess
import sys
import time
import traceback

from .util import Fail, ENGINE, ENV, ROOT, LOG_ROOT, log
from . import products, state


def lock_path(p):
    return os.path.join(products.state_dir(p["id"]), "lock")


def log_path(p):
    return os.path.join(products.state_dir(p["id"]), "job.log")


def start(p, name, **info):
    j = state.job(p)
    if j.get("status") == "running":
        return j
    j = dict(info, name=name, status="running", started=time.time(), phase="Starting", fraction=0.02, seen=False, pid=None)
    state.new_job(p, j)
    out = open(log_path(p), "w")
    out.write("%s %s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), name, info.get("version", "")))
    out.flush()
    proc = subprocess.Popen([sys.executable, os.path.join(ENGINE, "run.py"), "job", p["id"], name], cwd=ROOT, env=ENV,
                            stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
    state.set_job(p, pid=proc.pid)
    log(p["id"], "started job %s (pid %d) %s" % (name, proc.pid, info.get("version", "")))
    return state.job(p)


def stop(p):
    j = state.job(p)
    if j.get("status") == "running" and j.get("pid"):
        try:
            os.killpg(int(j["pid"]), signal.SIGTERM)
        except (OSError, ValueError):
            pass
        state.set_job(p, status="failed", title="Stopped", message="You stopped it. Nothing that was finished is lost.",
                      kind="stopped", seen=False)
        log(p["id"], "stopped job %s" % j.get("name"))


def phase(p):
    def set_phase(text, fraction=None):
        changes = {"phase": text}
        if fraction is not None:
            changes["fraction"] = fraction
        state.set_job(p, **changes)
        print("· %s" % text, flush=True)
    return set_phase


def run_job(pid, name):
    """The detached process."""
    from . import pipeline
    p = products.get(pid)
    if not p:
        return
    fd = os.open(lock_path(p), os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        state.set_job(p, status="failed", title="Another step is running", seen=False,
                      message="%s already has a step running (maybe in another window). Wait for it, then try again." % p["name"])
        return
    state.set_job(p, pid=os.getpid(), status="running")
    caf = None
    if name in ("build", "publish"):
        try:
            caf = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    j = state.job(p)
    try:
        fn = {"build": pipeline.job_build, "publish": pipeline.job_publish, "wait": pipeline.job_wait,
              "save": pipeline.job_save, "pullback": pipeline.job_pullback}[name]
        fn(p, j, phase(p))
        state.set_job(p, status="ok", finished=time.time(), seen=False, fraction=1.0)
        log(p["id"], "job %s %s: done" % (state.job(p).get("name"), j.get("version")))
    except Fail as f:
        state.set_job(p, status="failed", title=f.title, message=f.message, actions=f.actions, kind=f.kind,
                      finished=time.time(), seen=False)
        print("FAILED: %s\n%s" % (f.title, f.message), flush=True)
        log(p["id"], "job %s %s failed: %s — %s" % (name, j.get("version"), f.title, f.message.replace("\n", " ")[:400]))
    except SystemExit:
        raise
    except Exception as e:
        traceback.print_exc()
        state.set_job(p, status="failed", title="Something went wrong", seen=False, finished=time.time(),
                      message="%s\n\nShow Log has the details; Export Diagnostics packs them up for a bug report." % e)
        log(p["id"], "job %s crashed: %r" % (name, e))
    finally:
        keep = os.path.join(LOG_ROOT, p["id"])
        os.makedirs(keep, exist_ok=True)
        try:
            shutil.copy(log_path(p), os.path.join(keep, "%s-%s-%s.log" % (name, j.get("version", ""), time.strftime("%Y%m%d-%H%M%S"))))
        except OSError:
            pass
        if caf:
            caf.terminate()
        os.close(fd)
