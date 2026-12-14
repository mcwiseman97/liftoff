"""Where releases go: a git-pushed website, GitHub, GitLab, or Forgejo/Gitea/Codeberg Releases, S3 / R2, a folder,
or nowhere (build only).

Every host publishes the same staged files (the zip, the disk image, notes, appcast.xml, latest.json) and
always puts the update files up before the appcast, so the feed never points at a file that isn't there yet.
latest.json describes the newest release; the live check and "what's the last release?" read it.
"""

import json
import os
import re
import shutil
import urllib.parse

from .util import Fail, run, git, which, expand, short, read_text, write_text
from . import products, net, sparkle as sp, sitepage


def make(p):
    return {"git-site": GitSite, "github": GitHub, "gitlab": GitLab, "forgejo": Forgejo, "s3": S3, "folder": Folder}.get(p["host"]["kind"], NoHost)(p)


class Host:
    kind = "none"
    live = True         # has public URLs to check
    tags_release = False    # a release on a code host: the commit and tag are pushed before it
    label = ""

    def __init__(self, p):
        self.p = p
        self.c = p["host"].get(self.cfg_key, {}) if hasattr(self, "cfg_key") else {}

    # URLs -----------------------------------------------------------------
    def base_url(self, version):
        return ""

    def downloads_base(self, version):
        return self.base_url(version)

    def file_url(self, name, version, dmg=False):
        base = self.downloads_base(version) if dmg else self.base_url(version)
        return net.join(base, name) if base else ""

    def feed_url(self):
        b = self.base_url("")
        return net.join(b, "appcast.xml") if b else ""

    def latest_url(self):
        b = self.base_url("")
        return net.join(b, "latest.json") if b else ""

    def describe(self):
        return "nowhere (the files stay on this Mac)"

    # reading what's published -----------------------------------------------
    def read_published(self, name):
        """(found, text). Fail if it can't tell (no connection) rather than guessing "nothing published"."""
        url = net.join(self.base_url(""), name) if self.base_url("") else ""
        if not url:
            return False, ""
        st, body = net.fetch(url)
        if st == 200:
            return True, body.decode("utf-8", "replace")
        if st in (403, 404, 410):
            return False, ""
        raise Fail("Couldn't read what's published", "Fetching %s gave %s. Liftoff needs it to keep earlier releases in "
                   "the feed. Check the connection, then try again." % (url, st or "no answer"))

    def last_release(self):
        """(version, build) of the newest published release, or ("", "")."""
        found, text = self.read_published("latest.json")
        if found:
            try:
                d = json.loads(text)
                return str(d.get("version", "")), str(d.get("build", ""))
            except ValueError:
                pass
        if products.sparkle(self.p):
            found, text = self.read_published("appcast.xml")
            if found:
                return sp.latest(text)
        return "", ""

    # publishing -------------------------------------------------------------
    def publish(self, staged, m, phase):
        pass

    def pull_back(self, appcast_text, latest_text, m, phase):
        raise Fail("Nothing to pull back", "This product doesn't publish anywhere.")

    def checks(self):
        """[(title, ok, message, actions)]."""
        return []

    def committed_files(self):
        """Files in the project repo this host changes when publishing (they're part of the release commit)."""
        return []


class NoHost(Host):
    live = False

    def read_published(self, name):
        from .state import releases
        rel = releases(self.p)
        if name == "latest.json" and rel:
            return True, json.dumps(rel[-1])
        return False, ""


# ------------------------------------------------------------------ a folder

class Folder(Host):
    kind = "folder"
    cfg_key = "folder"

    @property
    def path(self):
        return expand(self.c.get("path"))

    @property
    def live(self):
        return bool(self.c.get("public_url"))

    def base_url(self, version):
        return self.c.get("public_url", "")

    def describe(self):
        return "the folder %s" % short(self.path)

    def read_published(self, name):
        f = os.path.join(self.path, name)
        if os.path.exists(f):
            return True, read_text(f)
        return False, ""

    def publish(self, staged, m, phase):
        if not os.path.isdir(self.path):
            raise Fail("Folder not found", "The release folder %s isn't there (is the drive connected?)." % short(self.path))
        phase("Copying the files to %s" % short(self.path), 0.3)
        for name in m["upload_order"]:
            shutil.copy2(os.path.join(staged, name), os.path.join(self.path, name + ".partial"))
            os.replace(os.path.join(self.path, name + ".partial"), os.path.join(self.path, name))
        prune_local(self.p, self.path, m)

    def pull_back(self, appcast_text, latest_text, m, phase):
        if appcast_text is not None:
            write_text(os.path.join(self.path, "appcast.xml"), appcast_text)
        write_text(os.path.join(self.path, "latest.json"), latest_text)

    def checks(self):
        ok = os.path.isdir(self.path) and os.access(self.path, os.W_OK)
        return [("Release folder", ok, "Releases are copied to %s." % short(self.path) if ok else
                 "The folder %s isn't there or can't be written to. Connect the drive or choose another folder in Settings."
                 % short(self.path), [("Settings", "settings")])]


def prune_local(p, folder, m):
    """Keeps the newest `host.keep` releases' files in a folder; older ones go (git history or backups keep them)."""
    from .state import releases
    keep = max(1, int(p["host"]["keep"] or 3))
    rel = [r for r in releases(p) if r.get("build") != m["build"]] + [m]
    old = rel[:-keep] if len(rel) > keep else []
    current = set(m["files"].keys())
    for r in old:
        for name in r.get("files", {}):
            if name in current or name in ("appcast.xml", "latest.json"):
                continue
            for d in (folder,):
                try:
                    os.remove(os.path.join(d, name))
                except OSError:
                    pass


# ------------------------------------------------------------------ a git-pushed website

class GitSite(Host):
    kind = "git-site"
    cfg_key = "git_site"

    @property
    def repo(self):
        return expand(self.c.get("repo"))

    def updates_dir(self):
        return os.path.join(self.repo, self.c.get("updates_dir", "").strip("/"))

    def downloads_dir(self):
        d = self.c.get("downloads_dir", "").strip("/")
        return os.path.join(self.repo, d) if d else self.updates_dir()

    def base_url(self, version):
        return self.c.get("updates_url", "")

    def downloads_base(self, version):
        return self.c.get("downloads_url") or self.c.get("updates_url", "")

    def describe(self):
        u = self.c.get("updates_url", "")
        host = re.sub(r"^https?://([^/]+).*", r"\1", u) if u else short(self.repo)
        return "your website (%s)" % host

    def read_published(self, name):
        # The repo is the truth for the files; the public URL may lag behind a deploy.
        f = os.path.join(self.updates_dir(), name)
        if os.path.exists(f):
            return True, read_text(f)
        return False, ""

    def _pull(self):
        if not git("remote", cwd=self.repo).stdout.strip():
            return
        r = git("pull", "-q", "--rebase", "--autostash", cwd=self.repo, timeout=180)
        if r.returncode != 0:
            raise Fail("Couldn't update the website repo", "Getting the latest website failed:\n%s\n\nIf it mentions a "
                       "conflict, resolve it in %s, then try again." % (r.stderr.strip()[-400:], short(self.repo)),
                       [("Show Repo", "reveal:" + self.repo)])

    def sync(self):
        """Before reading the last release: make the local repo match the remote."""
        if os.path.isdir(os.path.join(self.repo, ".git")):
            self._pull()

    def publish(self, staged, m, phase):
        phase("Getting the latest website", 0.1)
        self._pull()
        os.makedirs(self.updates_dir(), exist_ok=True)
        os.makedirs(self.downloads_dir(), exist_ok=True)
        phase("Adding the release to the website repo", 0.2)
        for name in m["upload_order"]:
            dest = self.downloads_dir() if name == m.get("dmg") else self.updates_dir()
            shutil.copy2(os.path.join(staged, name), os.path.join(dest, name))
        prune_local(self.p, self.updates_dir(), m)
        if self.downloads_dir() != self.updates_dir():
            prune_local(self.p, self.downloads_dir(), m)
        if self.page_files():
            phase("Updating the app's page", 0.3)
            dl = m.get("dmg") or m.get("zip")
            sitepage.update(self.p, self.repo, self.c, m["version"], m["build"], m.get("notes") or [],
                            (m.get("urls") or {}).get(dl) or self.file_url(dl, m["version"], dmg=dl == m.get("dmg")) if dl else None)
        self._commit_push(products.fill_name(self.c.get("message") or "Release {app} {version}", self.p, m["version"],
                                             m["build"]), phase)

    def page_files(self):
        """The app's page files in the repo that Liftoff keeps current (relative paths)."""
        return [f for f in ((self.c.get("page_file") or "").strip("/"), (self.c.get("page_changelog") or "").strip("/")) if f]

    def _commit_push(self, message, phase):
        dirs = sorted({os.path.relpath(self.updates_dir(), self.repo), os.path.relpath(self.downloads_dir(), self.repo)})
        dirs += [f for f in self.page_files() if os.path.exists(os.path.join(self.repo, f))]
        git("add", "-A", "--", *dirs, cwd=self.repo)
        if git("diff", "--cached", "--quiet", cwd=self.repo).returncode != 0:
            r = git("commit", "-q", "-m", message, cwd=self.repo)
            if r.returncode != 0:
                raise Fail("Couldn't commit the website", (r.stderr or r.stdout).strip()[-400:])
        if not git("remote", cwd=self.repo).stdout.strip():
            raise Fail("The website repo has no remote", "%s has no remote to push to, so nothing can go live. Add one "
                       "(git remote add origin <url>), then click Publish Again." % short(self.repo))
        phase("Pushing the website", 0.4)
        r = git("push", "-q", cwd=self.repo, timeout=300)
        if r.returncode != 0:
            r2 = git("pull", "-q", "--rebase", cwd=self.repo, timeout=180)
            r = git("push", "-q", cwd=self.repo, timeout=300) if r2.returncode == 0 else r2
        if r.returncode != 0:
            msg = r.stderr.strip()
            hint = ""
            if re.search(r"protected branch|GH006|pre-receive hook declined", msg):
                hint = ("\n\nThe branch is protected, so pushes need a pull request. Liftoff doesn't open pull requests "
                        "yet: push the commit to a branch and merge it, then click Check Again.")
            elif re.search(r"large|GH001|exceeds", msg, re.I):
                hint = "\n\nA file is over GitHub's 100 MB limit. Use GitHub Releases or S3/R2 for the files (Settings › Hosting)."
            raise Fail("Couldn't push the website", "Pushing failed, so nothing went live:\n%s%s\n\nThe release stays ready "
                       "on this Mac. Click Publish Again to retry." % (msg[-400:], hint))

    def unpushed(self):
        if not os.path.isdir(os.path.join(self.repo, ".git")):
            return False
        return bool(git("log", "--format=%h", "@{u}..HEAD", "--", os.path.relpath(self.updates_dir(), self.repo),
                        cwd=self.repo).stdout.strip())

    def pull_back(self, appcast_text, latest_text, m, phase):
        self._pull()
        if appcast_text is not None:
            write_text(os.path.join(self.updates_dir(), "appcast.xml"), appcast_text)
        write_text(os.path.join(self.updates_dir(), "latest.json"), latest_text)
        if self.page_files():
            sitepage.pull_back(self.p, self.repo, self.c, m["version"], json.loads(latest_text))
        self._commit_push("Pull back %s %s" % (self.p["app"], m["version"]), phase)

    def checks(self):
        out = []
        isrepo = os.path.isdir(os.path.join(self.repo, ".git"))
        out.append(("Website repo", isrepo, "The website is %s." % short(self.repo) if isrepo else
                    "There's no git repo at %s. Clone your website there, or choose its folder in Settings › Hosting."
                    % short(self.repo), [("Settings", "settings")]))
        if isrepo:
            remote = git("remote", cwd=self.repo).stdout.strip()
            ok = bool(remote) and git("ls-remote", "-q", "--heads", cwd=self.repo, timeout=60).returncode == 0
            out.append(("Website remote", ok, "Pushing reaches the remote." if ok else
                        "The website repo can't reach its remote (none set, no connection, or no access). Pushing from "
                        "Terminal in %s shows the reason." % short(self.repo), []))
        url = self.c.get("updates_url", "")
        out.append(("Website address", url.startswith("https://"), "Updates are served from %s." % url if url else
                    "Settings › Hosting needs the public https address of the updates folder.", [("Settings", "settings")]))
        page = (self.c.get("page_file") or "").strip("/")
        if isrepo and page:
            why = sitepage.problem(os.path.join(self.repo, page))
            found = {} if why else sitepage.fields_in(os.path.join(self.repo, page))
            out.append(("App's page", not why, why + " Fix it, or clear it in Settings › Website page." if why else
                        "Each release sets %s in %s." % (", ".join(found[k] for k in ("version", "date", "download")
                                                                  if k in found), page), [("Settings", "settings")]))
        if isrepo and self.page_files():
            dirty = [line[3:] for line in git("status", "--porcelain", "--", *self.page_files(), cwd=self.repo).stdout.splitlines()
                     if line.strip()]
            if dirty:
                names = ", ".join(dirty)
                out.append(("Page changes", False, "%s has changes that aren't committed. The release commit would "
                            "include them and put them live. Commit or undo them in the website repo first." % names,
                            [("Show Repo", "reveal:" + self.repo)]))
        log = (self.c.get("page_changelog") or "").strip("/")
        if isrepo and log:
            ok = os.path.isdir(os.path.dirname(os.path.join(self.repo, log)))
            out.append(("Page changelog", ok, "Each release's notes go at the top of %s." % log if ok else
                        "There's no folder for %s in the website repo." % log, [("Settings", "settings")]))
        return out


# ------------------------------------------------------------------ GitHub Releases

class GitHub(Host):
    kind = "github"
    tags_release = True
    label = "GitHub Releases"
    cfg_key = "github"

    def repo(self):
        if self.c.get("repo"):
            return self.c["repo"].strip()
        return github_repo_of(products.project_dir(self.p))

    def gh(self, *args, timeout=600):
        return run(["gh"] + list(args) + ["--repo", self.repo()], timeout=timeout, cwd=products.project_dir(self.p))

    def repo_mode(self):
        return self.c.get("appcast") == "repo"

    def base_url(self, version):
        # file URLs of one release; "" when asked without a version (the feed lives elsewhere)
        if not version:
            return "https://github.com/%s/releases/latest/download" % self.repo()
        return "https://github.com/%s/releases/download/%s" % (self.repo(), products.tag_for(self.p, version))

    def feed_url(self):
        if self.repo_mode():
            return self.c.get("feed_url", "")
        return "https://github.com/%s/releases/latest/download/appcast.xml" % self.repo()

    def latest_url(self):
        if self.repo_mode():
            f = self.c.get("feed_url", "")
            return f.rsplit("/", 1)[0] + "/latest.json" if f else ""
        return "https://github.com/%s/releases/latest/download/latest.json" % self.repo()

    def describe(self):
        return "GitHub Releases (%s)" % self.repo()

    def _repo_file(self, name):
        return os.path.join(products.project_dir(self.p), self.c.get("appcast_dir", "docs").strip("/"), name)

    def committed_files(self):
        if not self.repo_mode():
            return []
        d = self.c.get("appcast_dir", "docs").strip("/")
        return [os.path.join(d, n) for n in ("appcast.xml", "latest.json")]

    def read_published(self, name):
        if self.repo_mode():
            f = self._repo_file(name)
            return (True, read_text(f)) if os.path.exists(f) else (False, "")
        r = self.gh("release", "view", "--json", "tagName", "-q", ".tagName", timeout=60)
        if r.returncode != 0:
            if re.search(r"release not found|Not Found|404", r.stderr, re.I):
                return False, ""
            raise Fail("Couldn't read GitHub Releases", "gh couldn't read %s's releases:\n%s" % (self.repo(), r.stderr.strip()[-300:]))
        tag = r.stdout.strip()
        tmp = os.path.join(products.state_dir(self.p["id"]), "gh-download")
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        r = self.gh("release", "download", tag, "--pattern", name, "--dir", tmp, timeout=120)
        f = os.path.join(tmp, name)
        if r.returncode == 0 and os.path.exists(f):
            return True, read_text(f)
        if re.search(r"no assets|not found|matched", r.stderr, re.I):
            return False, ""
        raise Fail("Couldn't read GitHub Releases", r.stderr.strip()[-300:])

    def publish(self, staged, m, phase):
        tag = products.tag_for(self.p, m["version"], m["build"])
        title = products.fill_name(self.c.get("title") or "{app} {version}", self.p, m["version"], m["build"])
        notes = os.path.join(staged, m["notes_md"])
        assets = [os.path.join(staged, n) for n in m["upload_order"]
                  if not (self.repo_mode() and n in ("appcast.xml", "latest.json"))]
        view = self.gh("release", "view", tag, "--json", "isDraft", timeout=60)
        if view.returncode == 0:
            phase("Uploading to the existing release %s" % tag, 0.2)
            r = self.gh("release", "upload", tag, "--clobber", *assets, timeout=3600)
        else:
            phase("Creating the GitHub release %s (uploading files)" % tag, 0.2)
            args = ["release", "create", tag] + assets + ["--title", title, "--notes-file", notes, "--draft"]
            if git("ls-remote", "--tags", self.p["git"]["remote"] or "origin", "refs/tags/" + tag,
                   cwd=products.project_dir(self.p), timeout=60).stdout.strip():
                args.append("--verify-tag")
            r = self.gh(*args, timeout=3600)
        if r.returncode != 0:
            raise Fail("Couldn't upload to GitHub", "gh couldn't make the release:\n%s\n\nNothing is public yet. Click "
                       "Publish Again." % (r.stderr or r.stdout).strip()[-500:])
        phase("Publishing the release", 0.4)
        r = self.gh("release", "edit", tag, "--draft=false", "--latest", timeout=120)
        if r.returncode != 0:
            raise Fail("Couldn't publish the GitHub release", (r.stderr or r.stdout).strip()[-400:])
        if self.repo_mode():
            phase("Updating the appcast in the repo", 0.45)
            for n in ("appcast.xml", "latest.json"):
                write_text(self._repo_file(n), read_text(os.path.join(staged, n)))
            push_repo_files(self.p, self.committed_files(), "Update appcast for %s %s" % (self.p["app"], m["version"]))

    def pull_back(self, appcast_text, latest_text, m, phase):
        tag = products.tag_for(self.p, m["version"], m["build"])
        if self.repo_mode():
            if appcast_text is not None:
                write_text(self._repo_file("appcast.xml"), appcast_text)
            write_text(self._repo_file("latest.json"), latest_text)
            push_repo_files(self.p, self.committed_files(), "Pull back %s %s" % (self.p["app"], m["version"]))
        # A draft isn't "latest", so releases/latest/download now serves the release before it.
        r = self.gh("release", "edit", tag, "--draft=true", timeout=120)
        if r.returncode != 0:
            raise Fail("Couldn't pull back the GitHub release", (r.stderr or r.stdout).strip()[-400:])

    def checks(self):
        out = []
        if not which("gh"):
            return [("GitHub CLI", False, "Publishing to GitHub Releases uses GitHub's gh tool. Install it with Homebrew "
                     "(brew install gh) or from cli.github.com, then sign in.",
                     [("Copy Command", "copy:brew install gh"), ("Open cli.github.com", "open:https://cli.github.com")])]
        r = run(["gh", "auth", "status"], timeout=30)
        if r.returncode != 0:
            return [("GitHub sign-in", False, "gh isn't signed in to GitHub. Run this in Terminal and follow its steps:\n\n"
                     "    gh auth login", [("Copy Command", "copy:gh auth login"), ("Open Terminal", "open:/System/Applications/Utilities/Terminal.app")])]
        repo = self.repo()
        if not repo:
            return [("GitHub repo", False, "The project has no GitHub remote, and Settings › Hosting names no repo. Add the "
                     "repo there (owner/name).", [("Settings", "settings")])]
        v = run(["gh", "repo", "view", repo, "--json", "visibility,viewerPermission"], timeout=60)
        if v.returncode != 0:
            return [("GitHub repo", False, "gh can't see %s:\n%s" % (repo, v.stderr.strip()[-300:]), [("Settings", "settings")])]
        info = json.loads(v.stdout or "{}")
        can = info.get("viewerPermission") in ("ADMIN", "MAINTAIN", "WRITE")
        out.append(("GitHub repo", can, "Releases go to %s." % repo if can else
                    "Your GitHub account can't make releases in %s (it needs write access)." % repo, []))
        public = info.get("visibility", "").upper() == "PUBLIC"
        if products.sparkle(self.p):
            out.append(("Public downloads", public, "The repo is public, so the app can download its updates." if public else
                        "%s is %s. The app can't download updates from a private repo's releases (it isn't signed in "
                        "to GitHub). Make the repo public, or publish the files to a website or S3/R2 instead."
                        % (repo, info.get("visibility", "private").lower()), [("Settings", "settings")]))
        if self.repo_mode() and not self.c.get("feed_url", "").startswith("https://"):
            out.append(("Appcast address", False, "With the appcast in the repo, Settings › Hosting needs its public "
                        "address (for example https://you.github.io/app/appcast.xml).", [("Settings", "settings")]))
        return out


# ------------------------------------------------------------------ GitLab, Forgejo, Gitea, and Codeberg Releases

def parse_remote(url):
    """("https://host", "owner/name") of a git remote URL (https, ssh, or git@host:path); ("", "") for anything else."""
    m = re.match(r"^(?:(\w[\w+.-]*)://)?(?:[^@/]+@)?([^/:]+)(?::(\d+))?[:/]+(.+?)(?:\.git)?/*$", (url or "").strip())
    if not m or "." not in m.group(2):
        return "", ""
    scheme, host, port, path = m.groups()
    if scheme in ("http", "https"):
        return "%s://%s%s" % (scheme, host, ":" + port if port else ""), path
    return "https://" + host, path


def remote_of(folder, remote="origin"):
    return parse_remote(git("remote", "get-url", remote or "origin", cwd=folder).stdout)


def host_name(server):
    return re.sub(r"^\w+://", "", server or "").split("/")[0]


class ForgeReleases(Host):
    """Releases on a code host other than GitHub. Like GitHub Releases, the commit and tag are pushed first, so the
    release points at the release's commit, and the appcast is a file in each release."""
    tags_release = True
    default_server = ""
    tool = ""
    others = ("github.com",)    # hosts this kind never is (a remote there isn't a guess for the server)

    def server(self):
        return (self.c.get("server") or "").strip().rstrip("/") or self.default_server

    def repo(self):
        if (self.c.get("repo") or "").strip():
            return self.c["repo"].strip().strip("/")
        rs, rp = remote_of(products.project_dir(self.p), self.p["git"]["remote"])
        return rp if rs and host_name(rs) == host_name(self.server()) else ""

    def project_url(self):
        return "%s/%s" % (self.server(), self.repo())

    def where(self):
        return self.repo() if host_name(self.server()) == host_name(self.default_server) else \
            "%s/%s" % (host_name(self.server()), self.repo())

    def tag(self, m):
        return products.tag_for(self.p, m["version"], m["build"])

    def title(self, m):
        return products.fill_name(self.c.get("title") or "{app} {version}", self.p, m["version"], m["build"])

    def describe(self):
        return "%s (%s)" % (self.label, self.where())

    def _download_dir(self):
        tmp = os.path.join(products.state_dir(self.p["id"]), "release-download")
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        return tmp

    def _install_check(self, url):
        return [(self.tool_title, False, "Publishing to %s uses the %s command-line tool. Install it with Homebrew "
                 "(brew install %s), then sign in." % (self.label, self.tool, self.tool),
                 [("Copy Command", "copy:brew install " + self.tool), ("Open Its Page", "open:" + url)])]


class GitLab(ForgeReleases):
    """GitLab.com or your own GitLab, through glab. GitLab has no draft releases: glab uploads the files first and then
    makes the release with all of them at once. The app reads /-/releases/permalink/latest/downloads/appcast.xml."""
    kind = "gitlab"
    cfg_key = "gitlab"
    default_server = "https://gitlab.com"
    others = ("github.com", "codeberg.org", "gitea.com")
    tool = "glab"
    tool_title = "GitLab CLI"
    label = "GitLab Releases"

    def glab(self, *args, timeout=600):
        return run(["glab"] + list(args) + ["-R", self.project_url()], timeout=timeout, cwd=products.project_dir(self.p))

    def base_url(self, version):
        if not version:
            return self.project_url() + "/-/releases/permalink/latest/downloads"
        return "%s/-/releases/%s/downloads" % (self.project_url(),
                                               urllib.parse.quote(products.tag_for(self.p, version), safe=""))

    def release(self, tag=None):
        """The release as GitLab describes it (the newest without a tag), or None when there's none."""
        r = self.glab("release", "view", *([tag] if tag else []), "-F", "json", timeout=60)
        if r.returncode != 0:
            if re.search(r"not found|404|no release", r.stderr + r.stdout, re.I):
                return None
            raise Fail("Couldn't read GitLab Releases", "glab couldn't read %s's releases:\n%s"
                       % (self.where(), (r.stderr or r.stdout).strip()[-300:]))
        try:
            return json.loads(r.stdout or "{}")
        except ValueError:
            raise Fail("Couldn't read GitLab Releases", "glab answered with something that isn't JSON:\n%s" % r.stdout[:300])

    @staticmethod
    def asset_names(rel):
        return [link.get("name", "") for link in ((rel or {}).get("assets") or {}).get("links") or []]

    def read_published(self, name):
        rel = self.release()
        if not rel or name not in self.asset_names(rel):
            return False, ""
        tmp = self._download_dir()
        r = self.glab("release", "download", rel.get("tag_name", ""), "--asset-name", name, "--dir", tmp, timeout=120)
        f = os.path.join(tmp, name)
        if r.returncode == 0 and os.path.exists(f):
            return True, read_text(f)
        raise Fail("Couldn't read GitLab Releases", (r.stderr or r.stdout).strip()[-300:])

    def publish(self, staged, m, phase):
        tag = self.tag(m)
        assets = [os.path.join(staged, n) for n in m["upload_order"]]
        rel = self.release(tag)
        r = None
        if rel is None:
            phase("Creating the GitLab release %s (uploading files)" % tag, 0.2)
            r = self.glab("release", "create", tag, *assets, "--name", self.title(m),
                          "--notes-file", os.path.join(staged, m["notes_md"]), "--no-update", timeout=3600)
        else:
            have = self.asset_names(rel)
            missing = [a for a in assets if os.path.basename(a) not in have]
            if missing:
                phase("Uploading to the existing release %s" % tag, 0.2)
                r = self.glab("release", "upload", tag, *missing, timeout=3600)
        if r is not None and r.returncode != 0:
            msg = (r.stderr or r.stdout).strip()
            hint = ""
            if re.search(r"413|too large|exceeds|size", msg, re.I):
                hint = ("\n\nA file is over the project's upload limit (100 MB on GitLab.com). Publish the files to "
                        "a website or S3/R2 instead (Settings › Hosting).")
            raise Fail("Couldn't upload to GitLab", "glab couldn't make the release:\n%s%s\n\nClick Publish Again to "
                       "retry; files already uploaded aren't sent twice." % (msg[-500:], hint))

    def pull_back(self, appcast_text, latest_text, m, phase):
        # GitLab has no drafts: deleting the release (its tag stays) makes permalink/latest the release before it.
        tag = self.tag(m)
        r = self.glab("release", "delete", tag, "--yes", timeout=120)
        if r.returncode != 0 and not re.search(r"not found|404", r.stderr, re.I):
            raise Fail("Couldn't pull back the GitLab release", (r.stderr or r.stdout).strip()[-400:])

    def checks(self):
        if not which("glab"):
            return self._install_check("https://gitlab.com/gitlab-org/cli")
        host = host_name(self.server())
        if run(["glab", "auth", "status", "--hostname", host], timeout=30).returncode != 0:
            cmd = "glab auth login --hostname " + host
            return [("GitLab sign-in", False, "glab isn't signed in to %s. Run this in Terminal and follow its "
                     "steps:\n\n    %s" % (host, cmd),
                     [("Copy Command", "copy:" + cmd), ("Open Terminal", "open:/System/Applications/Utilities/Terminal.app")])]
        if not self.repo():
            return [("GitLab project", False, "The project's git remote isn't on %s, and Settings › Hosting names no "
                     "project. Add it there (group/name)." % host, [("Settings", "settings")])]
        v = run(["glab", "repo", "view", self.project_url(), "-F", "json"], timeout=60)
        if v.returncode != 0:
            return [("GitLab project", False, "glab can't see %s:\n%s" % (self.where(), (v.stderr or v.stdout).strip()[-300:]),
                     [("Settings", "settings")])]
        try:
            info = json.loads(v.stdout or "{}")
        except ValueError:
            info = {}
        perms = info.get("permissions") or {}
        levels = [(perms.get(k) or {}).get("access_level") or 0 for k in ("project_access", "group_access")]
        can = max(levels) >= 30 if any(levels) else True     # Developer or above makes releases
        out = [("GitLab project", can, "Releases go to %s." % self.where() if can else
                "Your GitLab account can't make releases in %s (it needs the Developer role or above)." % self.where(), [])]
        if products.sparkle(self.p):
            vis = (info.get("visibility") or "private").lower()
            out.append(("Public downloads", vis == "public", "The project is public, so the app can download its "
                        "updates." if vis == "public" else "%s is %s. The app can't download updates from a project "
                        "that isn't public. Make it public, or publish the files to a website or S3/R2 instead."
                        % (self.where(), vis), [("Settings", "settings")]))
        return out


class Forgejo(ForgeReleases):
    """Codeberg, Forgejo, and Gitea, through tea. Releases are made as drafts, filled, then published, like GitHub;
    the app reads releases/download/latest/appcast.xml (the newest published release)."""
    kind = "forgejo"
    cfg_key = "forgejo"
    default_server = "https://codeberg.org"
    others = ("github.com", "gitlab.com")
    tool = "tea"
    tool_title = "tea (Gitea CLI)"

    @property
    def label(self):
        return "Codeberg Releases" if host_name(self.server()) == "codeberg.org" else "Forgejo/Gitea Releases"

    def login(self):
        """The name of tea's sign-in for this server, or ""."""
        if not hasattr(self, "_login"):
            self._login = ""
            r = run(["tea", "logins", "list", "--output", "json"], timeout=30)
            try:
                rows = json.loads(r.stdout or "[]") if r.returncode == 0 else []
            except ValueError:
                rows = []
            for row in rows:
                if host_name(row.get("url", "")).lower() == host_name(self.server()).lower():
                    self._login = row.get("name", "")
                    break
        return self._login

    def tea(self, command, *args, timeout=600):
        # tea reads flags only before its arguments: tea releases edit --login L --repo R <tag> ...
        return run(["tea"] + command.split() + ["--login", self.login(), "--repo", self.repo()] + list(args),
                   timeout=timeout, cwd=products.project_dir(self.p))

    def api(self, endpoint, out=None, timeout=60):
        args = ["api", "--login", self.login(), "--repo", self.repo()] + (["--output", out] if out else []) + [endpoint]
        return run(["tea"] + args, timeout=timeout, cwd=products.project_dir(self.p))

    def api_json(self, endpoint, missing=None):
        r = self.api(endpoint)
        try:
            d = json.loads(r.stdout or "null")
        except ValueError:
            d = None
        if r.returncode != 0 or d is None or (isinstance(d, dict) and d.get("message") and not d.get("id")):
            text = (r.stderr + r.stdout).strip()
            if missing is not None and re.search(r"not found|be found|404|does not exist", text, re.I):
                return missing
            raise Fail("Couldn't read %s" % self.label, "tea couldn't read %s:\n%s" % (self.where(), text[-300:]))
        return d

    def base_url(self, version):
        if not version:
            return self.project_url() + "/releases/download/latest"
        return "%s/releases/download/%s" % (self.project_url(), urllib.parse.quote(products.tag_for(self.p, version), safe=""))

    def release(self, tag):
        """The release with this tag, drafts included (the list shows drafts to people who can write; the tag endpoint
        doesn't), or None."""
        for rel in self.api_json("repos/{owner}/{repo}/releases?limit=50", missing=[]) or []:
            if rel.get("tag_name") == tag:
                return rel
        return None

    def read_published(self, name):
        rel = self.api_json("repos/{owner}/{repo}/releases/latest", missing={})
        asset = next((a for a in (rel or {}).get("assets") or [] if a.get("name") == name), None)
        if not asset:
            return False, ""
        f = os.path.join(self._download_dir(), name)
        r = self.api(asset["browser_download_url"], out=f, timeout=120)
        if r.returncode == 0 and os.path.exists(f):
            return True, read_text(f)
        raise Fail("Couldn't read %s" % self.label, (r.stderr or r.stdout).strip()[-300:])

    def publish(self, staged, m, phase):
        tag = self.tag(m)
        assets = [os.path.join(staged, n) for n in m["upload_order"]]
        rel = self.release(tag)
        if rel is None:
            phase("Creating the release %s as a draft (uploading files)" % tag, 0.2)
            args = ["--tag", tag, "--title", self.title(m),
                    "--note-file", os.path.join(staged, m["notes_md"]), "--draft"]
            for a in assets:
                args += ["--asset", a]
            r = self.tea("releases create", *args, timeout=3600)
        else:
            have = {a.get("name") for a in rel.get("assets") or []}
            missing = [a for a in assets if os.path.basename(a) not in have]
            r = None
            if missing:
                phase("Uploading to the existing release %s" % tag, 0.2)
                r = self.tea("releases assets create", tag, *missing, timeout=3600)
        if r is not None and r.returncode != 0:
            raise Fail("Couldn't upload to %s" % host_name(self.server()), "tea couldn't make the release:\n%s\n\n"
                       "Nothing is public yet. Click Publish Again; files already uploaded aren't sent twice."
                       % (r.stderr or r.stdout).strip()[-500:])
        phase("Publishing the release", 0.4)
        r = self.tea("releases edit", "--draft", "false", tag, timeout=120)
        if r.returncode != 0:
            raise Fail("Couldn't publish the release", (r.stderr or r.stdout).strip()[-400:])

    def pull_back(self, appcast_text, latest_text, m, phase):
        # A draft isn't the latest release, so releases/download/latest serves the release before it.
        r = self.tea("releases edit", "--draft", "true", self.tag(m), timeout=120)
        if r.returncode != 0:
            raise Fail("Couldn't pull back the release", (r.stderr or r.stdout).strip()[-400:])

    def checks(self):
        if not which("tea"):
            return self._install_check("https://gitea.com/gitea/tea")
        if run(["tea", "api", "--help"], timeout=30).returncode != 0:
            return [(self.tool_title, False, "This tea is too old for Liftoff (it has no tea api). Update it: "
                     "brew upgrade tea", [("Copy Command", "copy:brew upgrade tea")])]
        host = host_name(self.server())
        if not self.login():
            return [("%s sign-in" % host, False, "tea isn't signed in to %s. Run this in Terminal and follow its steps "
                     "(it asks for an access token: on %s, open Settings › Applications and make one that can read and "
                     "write repositories):\n\n    tea login add --url %s" % (host, host, self.server()),
                     [("Copy Command", "copy:tea login add --url " + self.server()),
                      ("Open Terminal", "open:/System/Applications/Utilities/Terminal.app")])]
        if not self.repo():
            return [("Repo", False, "The project's git remote isn't on %s, and Settings › Hosting names no repo. Add "
                     "it there (owner/name)." % host, [("Settings", "settings")])]
        try:
            info = self.api_json("repos/{owner}/{repo}")
        except Fail as f:
            return [("Repo", False, f.message, [("Settings", "settings")])]
        perms = info.get("permissions") or {}
        can = bool(perms.get("push") or perms.get("admin")) if perms else True
        out = [("Repo", can, "Releases go to %s." % self.where() if can else
                "Your %s account can't make releases in %s (it needs write access)." % (host, self.where()), [])]
        if products.sparkle(self.p):
            public = not info.get("private") and not info.get("internal")
            out.append(("Public downloads", public, "The repo is public, so the app can download its updates." if public
                        else "%s isn't public. The app can't download updates from a private repo's releases. Make it "
                        "public, or publish the files to a website or S3/R2 instead." % self.where(), [("Settings", "settings")]))
        return out


def github_repo_of(folder):
    url = git("remote", "get-url", "origin", cwd=folder).stdout.strip()
    m = re.search(r"github\.com[:/]+([^/]+/[^/]+?)(?:\.git)?/?$", url)
    return m.group(1) if m else ""


def push_repo_files(p, files, message):
    pdir = products.project_dir(p)
    git("add", "--", *files, cwd=pdir)
    if git("diff", "--cached", "--quiet", "--", *files, cwd=pdir).returncode != 0:
        r = git("commit", "-q", "-m", message, "--", *files, cwd=pdir)
        if r.returncode != 0:
            raise Fail("Couldn't commit the appcast", (r.stderr or r.stdout).strip()[-300:])
    r = git("push", "-q", p["git"]["remote"] or "origin", "HEAD", cwd=pdir, timeout=300)
    if r.returncode != 0:
        raise Fail("Couldn't push the appcast", "Pushing the appcast to the project repo failed:\n%s" % r.stderr.strip()[-400:])


# ------------------------------------------------------------------ S3 and S3-compatible storage (R2, B2, Spaces)

class S3(Host):
    kind = "s3"
    cfg_key = "s3"

    def uri(self, name):
        prefix = self.c.get("prefix", "").strip("/")
        return "s3://%s/%s" % (self.c.get("bucket", ""), (prefix + "/" if prefix else "") + name)

    def aws(self, *args, timeout=1800):
        extra = []
        if self.c.get("profile"):
            extra += ["--profile", self.c["profile"]]
        if self.c.get("endpoint"):
            extra += ["--endpoint-url", self.c["endpoint"]]
        if self.c.get("region"):
            extra += ["--region", self.c["region"]]
        return run(["aws"] + list(args) + extra, timeout=timeout)

    def base_url(self, version):
        return self.c.get("public_url", "")

    def describe(self):
        return "S3 storage (%s)" % (self.c.get("public_url") or self.c.get("bucket"))

    def read_published(self, name):
        r = self.aws("s3", "cp", self.uri(name), "-", "--only-show-errors", timeout=120)
        if r.returncode == 0:
            return True, r.stdout
        if re.search(r"404|Not Found|NoSuchKey|does not exist", r.stderr, re.I):
            return False, ""
        raise Fail("Couldn't read the bucket", "aws couldn't read %s:\n%s" % (self.uri(name), r.stderr.strip()[-300:]))

    def put(self, path, name, mutable):
        ctype = {"xml": "application/xml", "json": "application/json", "html": "text/html; charset=utf-8",
                 "md": "text/markdown; charset=utf-8", "dmg": "application/x-apple-diskimage",
                 "zip": "application/zip"}.get(name.rsplit(".", 1)[-1], "application/octet-stream")
        cache = "no-cache, max-age=0" if mutable else "public, max-age=31536000, immutable"
        r = self.aws("s3", "cp", path, self.uri(name), "--only-show-errors", "--content-type", ctype,
                     "--cache-control", cache)
        if r.returncode != 0:
            raise Fail("Couldn't upload %s" % name, "aws s3 cp failed:\n%s\n\nClick Publish Again to retry; files already "
                       "uploaded are uploaded again." % r.stderr.strip()[-400:])

    def publish(self, staged, m, phase):
        order = m["upload_order"]
        for i, name in enumerate(order):
            phase("Uploading %s" % name, 0.1 + 0.35 * i / max(1, len(order)))
            self.put(os.path.join(staged, name), name, mutable=name in ("appcast.xml", "latest.json"))

    def pull_back(self, appcast_text, latest_text, m, phase):
        tmp = products.state_dir(self.p["id"])
        if appcast_text is not None:
            write_text(os.path.join(tmp, "pullback-appcast.xml"), appcast_text)
            self.put(os.path.join(tmp, "pullback-appcast.xml"), "appcast.xml", True)
        write_text(os.path.join(tmp, "pullback-latest.json"), latest_text)
        self.put(os.path.join(tmp, "pullback-latest.json"), "latest.json", True)

    def checks(self):
        if not which("aws"):
            return [("AWS CLI", False, "Uploading to S3 or R2 uses the aws command-line tool. Install it with Homebrew "
                     "(brew install awscli) or from aws.amazon.com/cli.", [("Copy Command", "copy:brew install awscli")])]
        if not self.c.get("bucket"):
            return [("Bucket", False, "Settings › Hosting needs the bucket name.", [("Settings", "settings")])]
        r = self.aws("s3", "ls", self.uri(""), timeout=60)
        if r.returncode != 0:
            prof = self.c.get("profile") or "default"
            return [("Bucket access", False, "aws can't list %s:\n%s\n\nSave keys for the \"%s\" profile by running this in "
                     "Terminal (it asks for them; Liftoff never sees them):\n\n    aws configure --profile %s"
                     % (self.uri(""), r.stderr.strip()[-300:], prof, prof),
                     [("Copy Command", "copy:aws configure --profile %s" % prof)])]
        url = self.c.get("public_url", "")
        return [("Bucket access", True, "Uploads go to %s." % self.uri(""), []),
                ("Public address", url.startswith("https://"), "Downloads are served from %s." % url if url else
                 "Settings › Hosting needs the bucket folder's public https address (a custom domain or the r2.dev URL).",
                 [("Settings", "settings")])]
