"""Sparkle's EdDSA update key, signing update files, and the appcast.

Liftoff never makes or moves a key on its own: it shows the generate_keys command for the person to run.
The key stays where Sparkle keeps it (the login Keychain) or in a file the person chose.
"""

import base64
import email.utils
import hashlib
import os
import re
import shlex
import xml.etree.ElementTree as ET

from .util import Fail, run, SPARKLE_BIN, expand, short

SPARKLE_NS = "http://www.andymatuschak.org/xml-namespaces/sparkle"
DC_NS = "http://purl.org/dc/elements/1.1/"
ET.register_namespace("sparkle", SPARKLE_NS)
ET.register_namespace("dc", DC_NS)
S = "{%s}" % SPARKLE_NS


def tool(name):
    return os.path.join(SPARKLE_BIN, name)


def key_args(p):
    if p["updates"]["key"] == "file":
        return ["--ed-key-file", expand(p["updates"]["key_file"])]
    return ["--account", p["updates"]["key_account"] or "ed25519"]


def public_key(p):
    """The public half of the product's key, or "" if there's no key."""
    if p["updates"]["key"] == "file":
        path = expand(p["updates"]["key_file"])
        try:
            return public_from_private(open(path).read().strip())
        except (OSError, ValueError):
            return ""
    r = run([tool("generate_keys"), "--account", p["updates"]["key_account"] or "ed25519", "-p"], timeout=60)
    if r.returncode != 0:
        return ""
    lines = [l.strip() for l in r.stdout.splitlines() if l.strip()]
    return lines[-1] if lines and re.fullmatch(r"[A-Za-z0-9+/=]{40,}", lines[-1]) else ""


def commands(p, backup_path="~/Desktop/sparkle-key-%s.txt"):
    """The commands for the person to run, as strings."""
    gk = shlex.quote(tool("generate_keys"))
    acct = shlex.quote(p["updates"]["key_account"] or "ed25519")
    backup = backup_path % (p["updates"]["key_account"] or "ed25519") if "%s" in backup_path else backup_path
    return {
        "create": "%s --account %s" % (gk, acct),
        "export": "%s --account %s -x %s" % (gk, acct, backup),
        "import": "%s --account %s -f /path/to/your/backup.txt" % (gk, acct),
    }


def sign(p, path):
    """(signature, length) for an update file."""
    r = run([tool("sign_update")] + key_args(p) + [path], timeout=120)
    m = re.search(r'sparkle:edSignature="([^"]+)"\s+length="(\d+)"', r.stdout)
    if r.returncode != 0 or not m:
        msg = (r.stderr or r.stdout).strip()
        raise Fail("Couldn't sign the update", "Sparkle's sign_update couldn't sign %s with your update key (%s).\n\n%s\n\n"
                   "If macOS asked for Keychain access, click Build Again and choose Always Allow."
                   % (os.path.basename(path), key_where(p), msg[-400:]))
    sig, length = m.group(1), int(m.group(2))
    v = run([tool("sign_update")] + key_args(p) + ["--verify", path, sig], timeout=120)
    if v.returncode != 0:
        raise Fail("The update's signature doesn't check out", "Sparkle couldn't verify the signature it just made:\n%s"
                   % (v.stderr or v.stdout).strip()[-400:])
    return sig, length


def key_where(p):
    if p["updates"]["key"] == "file":
        return "the key file %s" % short(expand(p["updates"]["key_file"]))
    return "the Keychain item for account \"%s\"" % (p["updates"]["key_account"] or "ed25519")


# ------------------------------------------------------------------ Ed25519 public key from a private key file
# (Only to check that a key file matches the app's SUPublicEDKey; signing itself is Sparkle's sign_update.)

_P = 2 ** 255 - 19
_D = -121665 * pow(121666, _P - 2, _P) % _P
_GY = 4 * pow(5, _P - 2, _P) % _P


def _xrecover(y):
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P)
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P:
        x = x * pow(2, (_P - 1) // 4, _P) % _P
    return _P - x if x % 2 else x


_G = (_xrecover(_GY), _GY, 1, _xrecover(_GY) * _GY % _P)


def _add(a, b):
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    A = (y1 - x1) * (y2 - x2) % _P
    B = (y1 + x1) * (y2 + x2) % _P
    C = t1 * 2 * _D * t2 % _P
    Dd = z1 * 2 * z2 % _P
    E, F, G, H = B - A, Dd - C, Dd + C, B + A
    return (E * F % _P, G * H % _P, F * G % _P, E * H % _P)


def _mul(s, pt):
    q = (0, 1, 1, 0)
    while s:
        if s & 1:
            q = _add(q, pt)
        pt = _add(pt, pt)
        s >>= 1
    return q


def public_from_private(b64):
    raw = base64.b64decode(b64)
    if len(raw) == 96:      # older Sparkle format: private key (64 bytes) + public key (32 bytes)
        return base64.b64encode(raw[64:]).decode()
    if len(raw) != 32:
        raise ValueError("not a Sparkle key")
    h = hashlib.sha512(raw).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    x, y, z, _ = _mul(a, _G)
    zi = pow(z, _P - 2, _P)
    x, y = x * zi % _P, y * zi % _P
    enc = (y | ((x & 1) << 255)).to_bytes(32, "little")
    return base64.b64encode(enc).decode()


# ------------------------------------------------------------------ appcast

def new_feed(p, link=""):
    rss = ET.Element("rss", {"version": "2.0"})
    ch = ET.SubElement(rss, "channel")
    ET.SubElement(ch, "title").text = p["app"]
    if link:
        ET.SubElement(ch, "link").text = link
    ET.SubElement(ch, "description").text = "Updates for %s" % p["app"]
    ET.SubElement(ch, "language").text = "en"
    return rss


def parse(xml_text):
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        raise Fail("The current appcast can't be read", "The published appcast isn't valid XML (%s). Liftoff won't "
                   "replace it blind, since that would drop earlier releases. Fix or remove it on the host, then try again." % e)
    if root.find("channel") is None:
        raise Fail("The current appcast can't be read", "The published appcast has no <channel>. Fix or remove it, then try again.")
    return root


def item_build(item):
    v = item.find(S + "version")
    if v is not None and v.text:
        return v.text.strip()
    enc = item.find("enclosure")
    return (enc.get(S + "version") or "") if enc is not None else ""


def item_version(item):
    v = item.find(S + "shortVersionString")
    if v is not None and v.text:
        return v.text.strip()
    enc = item.find("enclosure")
    return (enc.get(S + "shortVersionString") or "") if enc is not None else ""


def latest(xml_text):
    """(version, build) of the newest item, or ("", "")."""
    from .util import vtuple
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return "", ""
    best = ("", "")
    for item in root.iter("item"):
        b = item_build(item)
        if b and vtuple(b) > vtuple(best[1] or "0"):
            best = (item_version(item), b)
    return best


def make_item(p, version, build, url, sig, length, min_os, notes_html="", notes_url=""):
    item = ET.Element("item")
    ET.SubElement(item, "title").text = "%s %s" % (p["app"], version)
    ET.SubElement(item, "pubDate").text = email.utils.formatdate(usegmt=True)
    ET.SubElement(item, S + "version").text = str(build)
    ET.SubElement(item, S + "shortVersionString").text = version
    if min_os:
        ET.SubElement(item, S + "minimumSystemVersion").text = min_os
    mode = p["updates"]["notes_in_app"]
    if mode == "embed" and notes_html:
        ET.SubElement(item, "description").text = notes_html
    elif mode == "link" and notes_url:
        ET.SubElement(item, S + "releaseNotesLink").text = notes_url
    ET.SubElement(item, "enclosure", {"url": url, "length": str(length), "type": "application/octet-stream",
                                      S + "edSignature": sig})
    return item


def merge(p, previous_xml, item, link=""):
    """The previous feed with `item` added (replacing one with the same build), newest first, trimmed."""
    from .util import vtuple
    root = parse(previous_xml) if previous_xml else new_feed(p, link)
    ch = root.find("channel")
    build = item_build(item)
    items = [i for i in ch.findall("item") if item_build(i) != build]
    for i in ch.findall("item"):
        ch.remove(i)
    items.append(item)
    items.sort(key=lambda i: vtuple(item_build(i)), reverse=True)
    for i in items[:max(1, int(p["updates"]["keep"] or 10))]:
        ch.append(i)
    return to_text(root)


def without(previous_xml, build):
    root = parse(previous_xml)
    ch = root.find("channel")
    for i in ch.findall("item"):
        if item_build(i) == str(build):
            ch.remove(i)
    return to_text(root)


def to_text(root):
    ET.indent(root, "  ")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def enclosure_urls(xml_text):
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    return [e.get("url") for e in root.iter("enclosure") if e.get("url")]
