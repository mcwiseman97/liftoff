"""Paths, running commands, saving files, logs, and the Fail exception."""

import datetime
import hashlib
import json
import os
import re
import subprocess
import time

HOME = os.path.expanduser("~")
ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# LIFTOFF_HOME moves everything (settings, state, logs) somewhere else: the tests use it.
_custom_home = os.environ.get("LIFTOFF_HOME")
ROOT = _custom_home or os.path.join(HOME, "Library/Application Support/Liftoff")
LOG_ROOT = os.path.join(ROOT, "Logs") if _custom_home else os.path.join(HOME, "Library/Logs/Liftoff")
PRODUCTS_DIR = os.path.join(ROOT, "products")
STATE_DIR = os.path.join(ROOT, "state")
CURRENT_FILE = os.path.join(ROOT, "current")
SPARKLE_BIN = os.path.join(ENGINE, "sparkle")


def _read_env_file(path):
    env = {}
    try:
        for line in open(path):
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    except OSError:
        pass
    return env


# Test mode: a test.env file in ROOT. Keys:
#   SKIP_NOTARIZE=1       never contact Apple's notary service
#   FAKE_BIN=<dir>        put stand-in tools (gh, glab, tea, aws) first on PATH
#   URL_MAP=<a>=><b>,...  fetch URLs starting with a from b instead
#   ALFRED_PREFS=<dir>    an Alfred.alfredpreferences folder to read and write
#   WORKFLOW_DIR=<dir>    the workflow folder whose keywords Liftoff keeps up to date
TEST = _read_env_file(os.path.join(ROOT, "test.env"))

ENV = dict(os.environ)
_path = [os.path.join(HOME, ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
if TEST.get("FAKE_BIN"):
    _path.insert(0, TEST["FAKE_BIN"])
ENV["PATH"] = ":".join(_path + [p for p in ENV.get("PATH", "").split(":") if p and p not in _path])
ENV.setdefault("LANG", "en_US.UTF-8")
ENV.pop("PYTHONPATH", None)


class Fail(Exception):
    """A problem the person can fix. actions are extra buttons: (label, action) pairs, where action is
    "copy:<text>", "open:<url or path>", "reveal:<path>", or an engine action name."""

    def __init__(self, title, message, actions=(), kind="problem"):
        Exception.__init__(self, title)
        self.title, self.message, self.actions, self.kind = title, message, list(actions), kind


def ensure_dirs():
    for d in (ROOT, PRODUCTS_DIR, STATE_DIR, LOG_ROOT):
        os.makedirs(d, exist_ok=True)


def run(args, cwd=None, timeout=None, env=None, input=None):
    """Runs a command; never raises. returncode 124 = timed out, 127 = couldn't start."""
    e = dict(ENV)
    if env:
        e.update(env)
    try:
        return subprocess.run(args, cwd=cwd, env=e, capture_output=True, text=True, timeout=timeout, input=input)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", "timed out after %ss" % timeout)
    except OSError as err:
        return subprocess.CompletedProcess(args, 127, "", str(err))


def git(*args, cwd=None, timeout=60):
    return run(["git"] + list(args), cwd=cwd, timeout=timeout, env={"GIT_TERMINAL_PROMPT": "0"})


def which(tool):
    for d in ENV["PATH"].split(":"):
        p = os.path.join(d, tool)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def load(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {} if default is None else default


def save(path, obj):
    """Atomic: a crash never leaves half a file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def read_text(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return default


def expand(path):
    return os.path.abspath(os.path.expanduser(path)) if path else ""


def short(path):
    return path.replace(HOME, "~", 1) if path and path.startswith(HOME) else path


def log(product, text):
    """Plain-text log per product and day; product None = Liftoff itself."""
    folder = os.path.join(LOG_ROOT, product or "_liftoff")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "ship-%s.log" % datetime.date.today().isoformat()), "a") as f:
        f.write("%s  %s\n" % (time.strftime("%H:%M:%S"), text))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fill(template, **values):
    """"{app}-{version}" style templates; unknown names stay as they are."""
    out = template or ""
    for k, v in values.items():
        out = out.replace("{%s}" % k, str(v))
    return out


def vtuple(v):
    """"1.10.2" -> (1, 10, 2); anything else compares as lowest."""
    parts = re.findall(r"\d+", str(v or ""))
    return tuple(int(p) for p in parts) if parts and re.fullmatch(r"[\d.]+", str(v)) else (-1,)


def is_build_number(b):
    return bool(re.fullmatch(r"\d+(\.\d+){0,2}", str(b or "")))


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SECRETS = [
    (re.compile(r"(?i)(authorization:\s*\w+\s+)\S+"), r"\1[removed]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "[token removed]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[key removed]"),
    (re.compile(r"(?i)(aws_secret_access_key\s*=\s*)\S+"), r"\1[removed]"),
    (re.compile(r"(?i)(password\s*[=:]\s*)\S+"), r"\1[removed]"),
]


def redact(text):
    """For diagnostics: no email addresses, tokens, keys, or home folder names."""
    text = EMAIL.sub("[email]", text)
    for pattern, repl in SECRETS:
        text = pattern.sub(repl, text)
    return text.replace(HOME, "~")
