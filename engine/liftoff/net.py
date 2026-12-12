"""Fetching from the web, with cache busting and test-mode URL rewriting."""

import time
import urllib.error
import urllib.parse
import urllib.request

from .util import TEST
from . import VERSION

UA = "Liftoff/%s (+https://github.com)" % VERSION


def _map(url):
    for pair in (TEST.get("URL_MAP") or "").split(","):
        if "=>" in pair:
            a, b = pair.split("=>", 1)
            if url.startswith(a.strip()):
                return b.strip() + url[len(a.strip()):]
    return url


def bust(url):
    sep = "&" if "?" in url else "?"
    return "%s%sliftoff=%d" % (url, sep, int(time.time() * 1000))


def fetch(url, timeout=20, nocache=True):
    """(status, bytes). status 0 = no connection."""
    u = _map(bust(url) if nocache else url)
    req = urllib.request.Request(u, headers={"User-Agent": UA, "Cache-Control": "no-cache", "Pragma": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except Exception:
        return 0, b""


def size(url, timeout=20):
    """(status, length or None) of a file URL, following redirects, without downloading it."""
    u = _map(bust(url))
    for method, headers in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        h = {"User-Agent": UA, "Cache-Control": "no-cache"}
        h.update(headers)
        req = urllib.request.Request(u, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                if method == "GET":
                    cr = r.headers.get("Content-Range", "")
                    if "/" in cr and cr.rsplit("/", 1)[1].isdigit():
                        return r.status, int(cr.rsplit("/", 1)[1])
                cl = r.headers.get("Content-Length")
                if cl and cl.isdigit() and (method == "HEAD" or r.status == 200):
                    return r.status, int(cl)
        except urllib.error.HTTPError as e:
            if method == "HEAD" and e.code in (403, 405, 501):
                continue
            return e.code, None
        except Exception:
            return 0, None
    return 200, None


def online():
    for url in ("https://www.apple.com/library/test/success.html", "https://github.com"):
        st, _ = fetch(url, timeout=10, nocache=False)
        if st and st < 500:
            return True
    return False


def join(base, name):
    return base.rstrip("/") + "/" + urllib.parse.quote(name)
