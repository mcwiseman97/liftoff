"""Unit tests for Liftoff's pure parts. Run: python3 -m unittest discover tests"""

import base64
import os
import plistlib
import shutil
import sys
import tempfile
import unittest

TMP = tempfile.mkdtemp(prefix="liftoff-unit-")
os.environ["LIFTOFF_HOME"] = os.path.join(TMP, "home")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "engine"))

from liftoff import products, versions, changelog, sparkle as sp, render, workflow, util, hosts, checks, icons, flow  # noqa: E402
from liftoff import packaging, sitepage, wizard  # noqa: E402


def product(**over):
    p = products.merged(products.DEFAULTS, {"id": "t", "name": "Build T", "app": "T", "aliases": ["bt"],
                                            "project": {"dir": TMP, "file": "T.xcodeproj", "scheme": "T"}})
    return products.merged(p, over)


class Templates(unittest.TestCase):
    def test_fill(self):
        p = product()
        self.assertEqual(products.file_base(p, "1.2.0"), "T-1.2.0")
        self.assertEqual(products.fill_name("{app}: {version}", p, "1.0", safe=True), "T- 1.0")
        self.assertEqual(products.fill_name("{app} {version}: {first_note}", p, "1.0", first_note="Hi"), "T 1.0: Hi")
        self.assertEqual(products.tag_for(p, "2.0.0"), "v2.0.0")


class Versions(unittest.TestCase):
    def test_semver(self):
        p = product()
        self.assertEqual(versions.next_version(p, "1.4.1", "patch"), "1.4.2")
        self.assertEqual(versions.next_version(p, "1.4.1", "minor"), "1.5.0")
        self.assertEqual(versions.next_version(p, "1.4", "major"), "2.0.0")
        self.assertEqual(versions.next_version(p, "garbage", "patch"), "0.0.1")

    def test_calendar(self):
        import datetime
        p = product(version={"style": "calendar"})
        t = datetime.date.today()
        pre = "%d.%d" % (t.year, t.month)
        self.assertEqual(versions.next_version(p, "2001.1.4", "patch"), pre + ".1")
        self.assertEqual(versions.next_version(p, pre + ".4", "patch"), pre + ".5")

    def test_builds(self):
        p = product()
        self.assertEqual(versions.next_build(p, "41", "41"), "42")
        self.assertEqual(versions.next_build(p, "50", "41"), "51")
        self.assertEqual(versions.next_build(p, "1.2.3", "1.2.3"), "1.2.4")
        p = product(version={"build": "date"})
        b = versions.next_build(p, "1", "")
        self.assertTrue(b.endswith("01") and len(b) == 10)
        self.assertEqual(versions.next_build(p, "1", "9999999999"), "10000000000")

    def test_check_numbers(self):
        versions.check_numbers("1.2.3", "5", "1.2.2", "4")
        with self.assertRaises(util.Fail):
            versions.check_numbers("1.2.3", "4", "1.2.2", "4")
        with self.assertRaises(util.Fail):
            versions.check_numbers("v1", "5", "", "")

    def test_replace_formats(self):
        d = tempfile.mkdtemp(dir=TMP)
        cases = {
            "project.pbxproj": ('MARKETING_VERSION = 1.0;\n\t\tMARKETING_VERSION = "1.0";\nMARKETING_VERSION = 1.0.1;\n',
                                'MARKETING_VERSION = 2.0;\n\t\tMARKETING_VERSION = "2.0";\nMARKETING_VERSION = 1.0.1;\n'),
            "project.xcproj": ('{"MARKETING_VERSION": "1.0", "X": "1.0"}', '{"MARKETING_VERSION": "2.0", "X": "1.0"}'),
            "Base.xcconfig": ("MARKETING_VERSION = 1.0 // note\nMARKETING_VERSION[sdk=macosx*] = 1.0\n",
                              "MARKETING_VERSION = 2.0 // note\nMARKETING_VERSION[sdk=macosx*] = 2.0\n"),
            "project.yml": ('    MARKETING_VERSION: "1.0"\n    MARKETING_VERSION: 1.0  # c\n',
                            '    MARKETING_VERSION: "2.0"\n    MARKETING_VERSION: 2.0  # c\n'),
        }
        for name, (before, after) in cases.items():
            path = os.path.join(d, name)
            open(path, "w").write(before)
            self.assertTrue(versions._replace_in(path, "MARKETING_VERSION", "1.0", "2.0"), name)
            self.assertEqual(open(path).read(), after, name)
            self.assertFalse(versions._replace_in(path, "MARKETING_VERSION", "9.9", "3.0"), name)


class Changelog(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(dir=TMP)
        self.p = product(project={"dir": self.d}, notes={"changelog": "CHANGELOG.md"})

    def test_marker(self):
        open(os.path.join(self.d, "CHANGELOG.md"), "w").write("# C\n\n%s\n\n## 1.0 — x\n- old\n" % changelog.MARKER)
        changelog.set_entry(self.p, "1.1", "2", ["New *thing*", "Fix"])
        text = open(os.path.join(self.d, "CHANGELOG.md")).read()
        self.assertLess(text.index("## 1.1"), text.index("## 1.0"))
        self.assertEqual(changelog.entry(self.p, "1.1"), ["New *thing*", "Fix"])
        self.assertEqual(changelog.entry(self.p, "1.0"), ["old"])
        changelog.set_entry(self.p, "1.1", "2", ["Replaced"])
        self.assertEqual(changelog.entry(self.p, "1.1"), ["Replaced"])
        changelog.remove_entry(self.p, "1.1")
        self.assertIsNone(changelog.entry(self.p, "1.1"))
        self.assertEqual(changelog.entry(self.p, "1.0"), ["old"])

    def test_no_marker_and_prefixes(self):
        open(os.path.join(self.d, "CHANGELOG.md"), "w").write("# C\n\n## [1.0] - 2020\n- old\n")
        self.assertEqual(changelog.entry(self.p, "1.0"), ["old"])
        self.assertIsNone(changelog.entry(self.p, "1.0.1"))
        changelog.set_entry(self.p, "1.0.1", "2", ["a"])
        text = open(os.path.join(self.d, "CHANGELOG.md")).read()
        self.assertTrue(text.startswith("# C\n\n## 1.0.1"))

    def test_no_file_setting(self):
        p = product(project={"dir": self.d}, notes={"changelog": ""})
        self.assertEqual(changelog.set_entry(p, "1", "1", ["x"]), "")

    def test_formats(self):
        self.assertIn("<code>a&lt;b</code>", changelog.notes_html(["`a<b`"]))
        self.assertEqual(changelog.clean("- a\n\n* b\n1. c\n• d"), ["a", "b", "c", "d"])


class Appcast(unittest.TestCase):
    def item(self, p, v, b):
        return sp.make_item(p, v, b, "https://x/T-%s.zip" % v, "SIG", 10, "14.0", notes_html="<ul><li>x</li></ul>")

    def test_merge_and_trim(self):
        p = product(updates={"keep": 2})
        xml = ""
        for v, b in (("1.0", "1"), ("1.1", "2"), ("1.2", "3")):
            xml = sp.merge(p, xml, self.item(p, v, b))
        self.assertEqual(xml.count("<item>"), 2)
        self.assertEqual(sp.latest(xml), ("1.2", "3"))
        xml = sp.merge(p, xml, self.item(p, "1.2", "3"))
        self.assertEqual(xml.count("<item>"), 2)
        xml = sp.without(xml, "3")
        self.assertEqual(sp.latest(xml), ("1.1", "2"))
        self.assertIn("xmlns:sparkle", xml)
        self.assertNotIn("ns0:", xml)

    def test_keeps_foreign_items(self):
        old = ('<?xml version="1.0"?><rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">'
               '<channel><title>T</title><item><title>old</title><enclosure url="u" sparkle:version="7" '
               'sparkle:shortVersionString="0.9" length="1" type="application/octet-stream"/></item></channel></rss>')
        p = product()
        self.assertEqual(sp.latest(old), ("0.9", "7"))
        xml = sp.merge(p, old, self.item(p, "1.0", "8"))
        self.assertEqual(xml.count("<item>"), 2)

    def test_bad_feed(self):
        with self.assertRaises(util.Fail):
            sp.merge(product(), "<rss><nope", self.item(product(), "1", "1"))

    def test_notes_modes(self):
        p = product(updates={"notes_in_app": "link"})
        it = sp.make_item(p, "1", "1", "u", "s", 1, "", notes_html="h", notes_url="https://n")
        self.assertIsNotNone(it.find(sp.S + "releaseNotesLink"))
        p = product(updates={"notes_in_app": "none"})
        it = sp.make_item(p, "1", "1", "u", "s", 1, "", notes_html="h")
        self.assertIsNone(it.find("description"))


class Keys(unittest.TestCase):
    def test_rfc8032(self):
        seed = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
        pub = base64.b64decode(sp.public_from_private(base64.b64encode(seed).decode()))
        self.assertEqual(pub.hex(), "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")

    def test_old_format(self):
        raw = os.urandom(64) + b"P" * 32
        self.assertEqual(base64.b64decode(sp.public_from_private(base64.b64encode(raw).decode())), b"P" * 32)


class Render(unittest.TestCase):
    def test_hides_unused(self):
        out = render.render({"title": "T", "steps": [{"title": "a", "state": "done"}], "choices": [{"title": "x"}],
                             "buttons": {"bPrimary": "Go"}})
        ids = out["update"]["ids"]
        self.assertFalse(ids["s0"]["hidden"])
        self.assertTrue(ids["s1"]["hidden"])
        self.assertFalse(ids["c0_row"]["hidden"])
        self.assertTrue(ids["c1_row"]["hidden"])
        self.assertTrue(ids["bLeft"]["hidden"])
        self.assertEqual(ids["bPrimary"]["text"], "Go")


class FieldLayers(unittest.TestCase):
    def test_fields_go_under_choices_or_alone(self):
        f = [{"label": "Version", "value": "1.2"}]
        ids = render.render({"choices": [{"title": "x"}], "fields": f})["update"]["ids"]
        self.assertFalse(ids["formBox"]["hidden"])
        self.assertTrue(ids["fieldsBox"]["hidden"])
        self.assertEqual(ids["f0"]["text"], "1.2")
        self.assertEqual(ids["g0"]["text"], "")
        ids = render.render({"fields": f})["update"]["ids"]
        self.assertTrue(ids["formBox"]["hidden"])
        self.assertFalse(ids["fieldsBox"]["hidden"])
        self.assertEqual(ids["g0"]["text"], "1.2")
        self.assertEqual(ids["f0"]["text"], "")

    def test_too_many_are_cut(self):
        ids = render.render({"choices": [{"title": str(n)} for n in range(10)]})["update"]["ids"]
        self.assertNotIn("c%d" % render.N_CHOICES, ids)


def png(path, width):
    """A minimal PNG header with the given width (enough for icons._png_width)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + width.to_bytes(4, "big") + width.to_bytes(4, "big"))


class Header(unittest.TestCase):
    def test_job_screens_keep_the_last_release(self):
        p = product(id="hdr")
        self.assertEqual(flow.screen(p, None, title="x")["sub"], "No release yet")
        flow.screen(p, {"l_ver": "1.2.0", "l_build": "13"}, title="x")
        self.assertEqual(flow.screen(p, None, title="Building")["sub"], "Last release 1.2.0 (build 13)")
        self.assertEqual(flow.screen(p, {"l_ver": "", "l_build": ""}, title="x")["sub"], "No release yet")


class Icons(unittest.TestCase):
    def test_finds_the_apps_own_largest_icon(self):
        d = tempfile.mkdtemp(dir=TMP)
        png(os.path.join(d, "App/Assets.xcassets/AppIcon.appiconset/a_256.png"), 256)
        png(os.path.join(d, "App/Assets.xcassets/AppIcon.appiconset/a_1024.png"), 1024)
        png(os.path.join(d, "Widgets/Assets.xcassets/AppIcon.appiconset/w_2048.png"), 2048)
        png(os.path.join(d, "build/Foo.app/AppIcon.appiconset/x.png"), 4096)
        self.assertTrue(icons.find_in_project(d).endswith("App/Assets.xcassets/AppIcon.appiconset/a_1024.png"))

    def test_icon_composer_file_comes_first_and_nothing_found_is_empty(self):
        d = tempfile.mkdtemp(dir=TMP)
        self.assertEqual(icons.find_in_project(d), "")
        png(os.path.join(d, "App/Assets.xcassets/AppIcon.appiconset/a.png"), 512)
        os.makedirs(os.path.join(d, "Icon/AppIcon.icon"))
        self.assertTrue(icons.find_in_project(d).endswith("Icon/AppIcon.icon"))

    def test_keywords_get_the_products_icon_and_stale_ones_go(self):
        d = tempfile.mkdtemp(dir=TMP)
        old = util.TEST.get("WORKFLOW_DIR")
        util.TEST["WORKFLOW_DIR"] = d
        proj = tempfile.mkdtemp(dir=TMP)
        png(os.path.join(proj, "A/Assets.xcassets/AppIcon.appiconset/a.png"), 128)
        p = product(id="iconapp", aliases=["ia"], project={"dir": proj, "file": "T.xcodeproj", "scheme": "T"})
        products.put(p)
        try:
            info = workflow.build_info(products.all_products())
            plistlib.dump(info, open(os.path.join(d, "info.plist"), "wb"))
            stale = os.path.join(d, "00000000-0000-0000-0000-000000000000.png")
            open(stale, "w").close()
            workflow.sync_icons(d)
            kw = [o["uid"] for o in info["objects"] if (o.get("config") or {}).get("liftoff_product") == "iconapp"]
            self.assertTrue(kw and all(os.path.exists(os.path.join(d, u + ".png")) for u in kw))
            self.assertFalse(os.path.exists(stale))
        finally:
            products.remove(p["id"])
            util.TEST["WORKFLOW_DIR"] = old


class Workflow(unittest.TestCase):
    def test_keywords_match_catches_leftovers(self):
        d = tempfile.mkdtemp(dir=TMP)
        old = util.TEST.get("WORKFLOW_DIR")
        util.TEST["WORKFLOW_DIR"] = d
        try:
            plistlib.dump(workflow.build_info([product(aliases=["bt"])]), open(os.path.join(d, "info.plist"), "wb"))
            self.assertFalse(workflow.keywords_match())      # "bt" is left over: no product has it
            plistlib.dump(workflow.build_info([]), open(os.path.join(d, "info.plist"), "wb"))
            self.assertTrue(workflow.keywords_match())
        finally:
            if old is None:
                util.TEST.pop("WORKFLOW_DIR", None)
            else:
                util.TEST["WORKFLOW_DIR"] = old

    def test_info_keeps_uids_and_lists_aliases(self):
        p = product(aliases=["bt", "build t"])
        info = workflow.build_info([p])
        kws = [o["config"]["keyword"] for o in info["objects"] if o["type"] == workflow.KW]
        self.assertEqual(kws, ["{var:new_keyword}", "bt", "build t"])
        again = workflow.build_info([p], info)
        self.assertEqual([o["uid"] for o in info["objects"]], [o["uid"] for o in again["objects"]])
        scripts = [o["config"]["script"] for o in info["objects"] if o["type"] == workflow.SCRIPT]
        self.assertTrue(any('"t"' in s for s in scripts))
        self.assertTrue(any("new:$(date +%s)" in s for s in scripts))
        plistlib.dumps(info)


class SiteBuild(unittest.TestCase):
    def site(self, build_script=True, built=None):
        d = tempfile.mkdtemp(dir=TMP)
        if build_script:
            open(os.path.join(d, "package.json"), "w").write('{"scripts": {"build": "node build.mjs"}}')
        for path in built or []:
            os.makedirs(os.path.join(d, path))
        return product(app="T", host={"kind": "git-site", "git_site": {
            "repo": d, "updates_dir": "apps/t/updates", "updates_url": "https://x.test/updates/t",
            "downloads_dir": "apps/t/download", "downloads_url": "https://x.test/download/t"}})

    def test_warns_when_the_build_may_skip_the_folders(self):
        msg = checks.site_build_warning(self.site(built=["dist/updates/other"]))
        self.assertIn("npm run build", msg)
        self.assertIn("updates/t", msg)

    def test_quiet_when_no_build_or_already_built(self):
        self.assertEqual(checks.site_build_warning(self.site(build_script=False)), "")
        self.assertEqual(checks.site_build_warning(self.site(built=["dist/updates/t", "dist/download/t"])), "")

    def test_quiet_for_folders_copied_as_they_are(self):
        p = self.site()
        p["host"]["git_site"].update(updates_dir="public/updates/t", downloads_dir="static/t")
        self.assertEqual(checks.site_build_warning(p), "")


class Redact(unittest.TestCase):
    def test(self):
        s = util.redact("x me@example.com ghp_abcdefghijklmnopqrstuvwxyz0123 AKIAABCDEFGHIJKLMNOP password=hunter2 %s/y"
                        % util.HOME)
        for bad in ("me@example.com", "ghp_", "AKIA", "hunter2", util.HOME):
            self.assertNotIn(bad, s)


class GitHubURLs(unittest.TestCase):
    def test(self):
        p = product(host={"kind": "github", "github": {"repo": "o/r"}})
        h = hosts.make(p)
        self.assertEqual(h.feed_url(), "https://github.com/o/r/releases/latest/download/appcast.xml")
        self.assertEqual(h.file_url("T-1.0.zip", "1.0"), "https://github.com/o/r/releases/download/v1.0/T-1.0.zip")


class ForgeHosts(unittest.TestCase):
    def test_remote_parsing(self):
        for url, want in [("git@gitlab.com:group/sub/app.git", ("https://gitlab.com", "group/sub/app")),
                          ("https://codeberg.org/me/app.git", ("https://codeberg.org", "me/app")),
                          ("https://git.example.com:8443/me/app/", ("https://git.example.com:8443", "me/app")),
                          ("ssh://git@git.example.com:2222/me/app.git", ("https://git.example.com", "me/app")),
                          ("/Users/me/remote.git", ("", "")), ("", ("", ""))]:
            self.assertEqual(hosts.parse_remote(url), want, url)

    def test_gitlab_urls(self):
        h = hosts.make(product(host={"kind": "gitlab", "gitlab": {"server": "https://gitlab.com", "repo": "g/sub/r"}}))
        self.assertEqual(h.feed_url(), "https://gitlab.com/g/sub/r/-/releases/permalink/latest/downloads/appcast.xml")
        self.assertEqual(h.file_url("T 1.0.zip", "1.0"), "https://gitlab.com/g/sub/r/-/releases/v1.0/downloads/T%201.0.zip")
        self.assertEqual(h.describe(), "GitLab Releases (g/sub/r)")
        self.assertTrue(h.tags_release)

    def test_forgejo_urls(self):
        h = hosts.make(product(host={"kind": "forgejo", "forgejo": {"server": "https://codeberg.org/", "repo": "o/r"}}))
        self.assertEqual(h.latest_url(), "https://codeberg.org/o/r/releases/download/latest/latest.json")
        self.assertEqual(h.file_url("T-1.0.zip", "1.0"), "https://codeberg.org/o/r/releases/download/v1.0/T-1.0.zip")
        self.assertEqual(h.describe(), "Codeberg Releases (o/r)")
        h = hosts.make(product(host={"kind": "forgejo", "forgejo": {"server": "https://git.example.com", "repo": "o/r"}}))
        self.assertEqual(h.describe(), "Forgejo/Gitea Releases (git.example.com/o/r)")

    def test_code_hosts_push_before_the_release(self):
        for kind in ("github", "gitlab", "forgejo"):
            steps = [k for k, _ in flow.steps_for(product(host={"kind": kind}))]
            self.assertNotIn("save", steps, kind)
        self.assertIn("save", [k for k, _ in flow.steps_for(product(host={"kind": "s3"}))])


class DiskImageDesign(unittest.TestCase):
    def test_standard_design_ignores_custom_fields(self):
        spec = packaging.background_spec(product(packages={"dmg": "default", "dmg_colors": ["#000000", "#000000"],
                                                           "dmg_tagline": "x", "dmg_pattern": "grid"}))
        self.assertEqual((spec["top"], spec["title"], spec["tagline"], spec["pattern"]), ("#F8F9FC", "T", "", "none"))
        self.assertEqual(spec["hint"], "Drag T to Applications")

    def test_own_design(self):
        spec = packaging.background_spec(product(packages={
            "dmg": "styled", "dmg_colors": ["#111111", "#222222"], "dmg_text_color": "#FFFFFF", "dmg_accent": "",
            "dmg_title": "{app} Pro", "dmg_tagline": "Hi", "dmg_pattern": "nope"}))
        self.assertEqual((spec["top"], spec["bottom"], spec["accent"], spec["title"], spec["tagline"], spec["pattern"]),
                         ("#111111", "#222222", "#FFFFFF", "T Pro", "Hi", "none"))

    def test_older_products_move_over(self):
        old = {"dmg": "styled", "dmg_colors": ["#1E2B4A", "#3E5F9C"], "dmg_text_color": "#FFFFFF", "dmg_background": ""}
        for raw, want in [(old, ("default", "{app}")),
                          (dict(old, dmg_colors=["#0E4F4C", "#1F8A84"]), ("styled", "")),
                          (dict(old, dmg_background="~/bg.png"), ("styled", "")),
                          (dict(old, dmg="plain"), ("plain", "{app}")),
                          (dict(old, dmg_title="{app}"), ("styled", "{app}"))]:
            pk = products.merged(products.DEFAULTS, {"packages": raw})["packages"]
            products._upgrade_dmg(raw, pk)
            self.assertEqual((pk["dmg"], pk["dmg_title"]), want, raw)


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


class SitePage(unittest.TestCase):
    def write(self, name, text):
        d = tempfile.mkdtemp(dir=TMP)
        path = os.path.join(d, name)
        open(path, "w").write(text)
        return path

    def test_json_changes_in_place(self):
        path = self.write("app.json", '{\n  "icon": { "light": "a.png" },\n  "version": "0.1.1",\n  "updated": "2026-12-11",\n'
                                      '  "download": "https://x.test/A-0.1.1.dmg",\n  "summary": "Apple\u2019s Calendar"\n}\n')
        self.assertEqual(sitepage.update_details(path, "0.1.4", "2026-12-13", "https://x.test/A-0.1.4.dmg"),
                         ["download", "updated", "version"])
        self.assertEqual(open(path).read(), '{\n  "icon": { "light": "a.png" },\n  "version": "0.1.4",\n  "updated": "2026-12-13",\n'
                                            '  "download": "https://x.test/A-0.1.4.dmg",\n  "summary": "Apple\u2019s Calendar"\n}\n')

    def test_only_fields_already_there(self):
        path = self.write("app.json", '{"name": "A", "latestVersion": "1.0"}')
        sitepage.update_details(path, "1.1", "2026-12-13", "https://x.test/A.dmg")
        self.assertEqual(open(path).read(), '{"name": "A", "latestVersion": "1.1"}')

    def test_nested_same_key_is_left_alone(self):
        path = self.write("app.json", '{"old": {"version": "1.0"}, "version": "1.0"}')
        sitepage.update_details(path, "2.0")
        import json
        self.assertEqual(json.load(open(path)), {"old": {"version": "1.0"}, "version": "2.0"})

    def test_yaml_front_matter(self):
        path = self.write("index.md", '---\ntitle: A\nversion: "1.0"\ndate: 2026-01-01  # shown on the page\n'
                                      'download_url: https://x.test/a.dmg\n---\n\nversion: 1.0 in the body stays\n')
        sitepage.update_details(path, "1.1", "2026-12-13", "https://x.test/b.dmg")
        self.assertEqual(open(path).read(), '---\ntitle: A\nversion: "1.1"\ndate: 2026-12-13  # shown on the page\n'
                                            'download_url: "https://x.test/b.dmg"\n---\n\nversion: 1.0 in the body stays\n')

    def test_toml_front_matter(self):
        path = self.write("index.md", '+++\ntitle = "A"\nversion = "1.0"\n+++\nBody\n')
        sitepage.update_details(path, "1.1")
        self.assertEqual(open(path).read(), '+++\ntitle = "A"\nversion = "1.1"\n+++\nBody\n')

    def test_problems(self):
        self.assertIn("no version field", sitepage.problem(self.write("app.json", '{"name": "A"}')))
        self.assertIn("valid JSON", sitepage.problem(self.write("app.json", '{"name": ')))
        self.assertIn("front matter", sitepage.problem(self.write("page.md", "# A\n")))
        self.assertEqual(sitepage.problem(self.write("app.json", '{"version": "1"}')), "")

    def test_changelog_entry_and_pull_back(self):
        repo = tempfile.mkdtemp(dir=TMP)
        os.makedirs(os.path.join(repo, "apps", "a"))
        open(os.path.join(repo, "apps", "a", "app.json"), "w").write('{"version": "1.0", "download": "old"}')
        open(os.path.join(repo, "apps", "a", "changelog.md"), "w").write("# Changelog\n\n## 1.0 — 2026-01-01\n- First\n")
        cfg = {"page_file": "apps/a/app.json", "page_changelog": "/apps/a/changelog.md"}
        p = product()
        self.assertEqual(sitepage.update(p, repo, cfg, "1.1", "2", ["New thing"], "https://x.test/A-1.1.dmg"),
                         ["apps/a/app.json", "apps/a/changelog.md"])
        log = open(os.path.join(repo, "apps", "a", "changelog.md")).read()
        self.assertTrue(log.startswith("# Changelog\n\n## 1.1 — ") and "- New thing\n\n## 1.0" in log)
        self.assertEqual(sitepage.update(p, repo, cfg, "1.1", "2", ["New thing"], "https://x.test/A-1.1.dmg"), [])
        sitepage.pull_back(p, repo, cfg, "1.1", {"version": "1.0", "files": {"A-1.0.zip": {"kind": "zip", "url": "z"},
                                                                            "A-1.0.dmg": {"kind": "dmg", "url": "d"}}})
        self.assertEqual(open(os.path.join(repo, "apps", "a", "app.json")).read(), '{"version": "1.0", "download": "d"}')
        self.assertNotIn("## 1.1", open(os.path.join(repo, "apps", "a", "changelog.md")).read())

    def test_guess_near_the_updates_folder(self):
        repo = tempfile.mkdtemp(dir=TMP)
        os.makedirs(os.path.join(repo, "apps", "a", "updates"))
        open(os.path.join(repo, "apps", "a", "app.json"), "w").write('{"version": "1.0"}')
        open(os.path.join(repo, "apps", "a", "changelog.md"), "w").write("# Changelog\n")
        self.assertEqual(sitepage.guess(repo, "apps/a/updates"), ("apps/a/app.json", "apps/a/changelog.md"))
        self.assertEqual(sitepage.guess(repo, "updates/a"), ("", ""))

    def test_every_setup_step_fits_the_window(self):
        self.assertLessEqual(len(wizard.STEPS), render.N_STEPS)


if __name__ == "__main__":
    unittest.main()
