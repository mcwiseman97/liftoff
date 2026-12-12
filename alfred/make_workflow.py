#!/usr/bin/env python3
"""Builds the Liftoff Alfred workflow folder: info.plist, icon.png, liftoff.alfredui (the window), and a copy of
the engine. alfred/build.sh zips it into dist/Liftoff.alfredworkflow.

    python3 alfred/make_workflow.py <out folder>

The window has fixed slots (see engine/liftoff/render.py) that the engine fills or hides on every update.
"""

import json
import os
import plistlib
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "engine"))
from liftoff import workflow, render  # noqa: E402

OUT = os.path.abspath(sys.argv[1])
UIDIR = os.path.join(OUT, "liftoff.alfredui")
SUBTLE = {"light": "#00000008", "dark": "#ffffff0d"}
WINDOW_W, WINDOW_H, STEPS_W = 1060, 760, 250
BODY_WIDTH = WINDOW_W - 2 * 16 - STEPS_W - 14 - 2 * 18   # root padding, steps panel, gap, panel padding
VALUES = (["{value:f%d.text}" % i for i in range(render.N_FIELDS)] + ["{value:notes.text}"]
          + ["{value:g%d.text}" % i for i in range(render.N_FIELDS)])
BUSY = {"type": "json", "src": {"update": {"ids": dict(
    {b: {"enabled": False} for b in render.BUTTONS},
    status={"text": "Working…", "colour": "secondaryLabelColor"})}}}


def script(*args, async_=False):
    s = {"type": "script", "src": "scripts/liftoff", "args": list(args)}
    if async_:
        s["async"] = True
    return s


def press(slot):
    return [BUSY, script("act", "{value:ctx.text}", slot, *VALUES, async_=True)]


def label(id_, text="", size=13, weight=None, colour="labelColor", wrap=False, **extra):
    font = {"size": size}
    if weight:
        font["weight"] = weight
    c = {"type": "label", "text": text, "font": font, "colour": colour, "linebreak": "wordwrap" if wrap else "truncatetail"}
    if id_:
        c["id"] = id_
    c.update(extra)
    return c


def button(id_, text, slot=None, shortcut=None, **extra):
    b = {"id": id_, "type": "button", "text": text, "bordershape": "capsule", "effect": "glass",
         "events": [{"triggers": "actioned", "action": press(slot or id_)}]}
    if shortcut:
        b["shortcut"] = shortcut
    b.update(extra)
    return b


def step_row(i):
    # One line per step: icon and title on the left, a short note (truncated) in the rest, so all 15 setup
    # steps fit on a laptop screen.
    return {"id": "s%d" % i, "type": "view", "layout": "border", "spacing": 6, "padding": 1, "hidden": True,
            "constraints": {"stretch": "horizontal"},
            "components": [
                {"constraints": {"region": "left", "position": "centre"}, "type": "view", "layout": "inline",
                 "spacing": 7, "components": [
                     {"constraints": {"size": {"width": 15, "height": 15}},
                      "id": "s%d_icon" % i, "type": "imageview", "image": {"type": "symbol", "src": "circle"},
                      "contenttintcolour": "tertiaryLabelColor"},
                     dict(label("s%d_title" % i, "", 12, "medium", "secondaryLabelColor"),
                          constraints={"size": {"width": 128}})]},
                dict(label("s%d_meta" % i, "", 11, None, "tertiaryLabelColor"), hidden=True,
                     constraints={"region": "centre", "position": "right", "stretch": "horizontal"})]}


def choice_row(i):
    # One line: check mark, the choice's button, and its description beside it (two lines at most).
    return {"id": "c%d_row" % i, "type": "view", "layout": "border", "spacing": 10, "hidden": True,
            "constraints": {"stretch": "horizontal"},
            "components": [
                {"constraints": {"region": "left", "position": "centre", "size": {"width": 18, "height": 18}},
                 "id": "c%d_mark" % i, "type": "imageview", "image": {"type": "symbol", "src": "circle"},
                 "contenttintcolour": "tertiaryLabelColor"},
                {"constraints": {"region": "centre"}, "type": "view", "layout": "border", "spacing": 12, "components": [
                    dict(button("c%d" % i, ""), constraints={"region": "left", "position": "centre"}),
                    dict(label("c%d_detail" % i, "", 11, None, "secondaryLabelColor", wrap=True), hidden=True,
                         constraints={"region": "centre", "position": "left", "stretch": "horizontal",
                                      "size": {"height": 28}})]}]}


def field_row(s, i):
    return {"id": "%s%d_row" % (s, i), "type": "view", "layout": "border", "spacing": 10, "hidden": True,
            "constraints": {"stretch": "horizontal"},
            "components": [
                dict(label("%s%d_label" % (s, i), "", 13, None, "secondaryLabelColor"),
                     constraints={"region": "left", "position": "centre", "size": {"width": 150}}),
                {"constraints": {"region": "centre", "stretch": "horizontal"}, "id": "%s%d" % (s, i), "type": "textfield",
                 "text": "", "placeholder": ""}]}


def rows(items, spacing):
    return {"type": "view", "layout": "inline", "direction": "vertical", "spacing": spacing,
            "constraints": {"stretch": "horizontal"}, "components": items}


# Alfred keeps the space of hidden parts, so these are layers of one stack, and only one shows at a time.
FILL = {"stretch": "both"}
form_box = {"id": "formBox", "type": "view", "layout": "border", "spacing": 16, "hidden": True, "constraints": FILL,
            "components": [
    dict(rows([choice_row(i) for i in range(render.N_CHOICES)], 6),
         constraints={"region": "top", "position": "left", "stretch": "horizontal"}),
    dict(rows([field_row("f", i) for i in range(render.N_FIELDS)], 7),
         constraints={"region": "centre", "position": "top", "stretch": "horizontal"})]}
fields_box = {"id": "fieldsBox", "type": "view", "layout": "border", "hidden": True, "constraints": FILL, "components": [
    dict(rows([field_row("g", i) for i in range(render.N_FIELDS)], 7),
         constraints={"region": "top", "position": "left", "stretch": "horizontal"})]}
notes_box = {"id": "notesBox", "type": "view", "layout": "border", "hidden": True, "constraints": FILL, "components": [
    {"constraints": {"region": "centre"}, "id": "notes", "type": "textarea", "text": "", "editable": True,
     "bordertype": "bezel", "font": {"size": 13}, "textinsets": {"horizontal": 6, "vertical": 6},
     "disableallsubstitutions": True}]}
log_box = {"id": "logBox", "type": "view", "layout": "border", "hidden": True, "constraints": FILL, "cornerradius": 8, "cliptobounds": True,
           "background": SUBTLE, "components": [
               {"constraints": {"region": "centre"}, "id": "log", "type": "textarea", "text": "", "editable": False,
                "background": None, "font": {"size": 11, "monospaced": True},
                "textinsets": {"horizontal": 8, "vertical": 8}, "behaviour": {"mode": "replace", "scroll": "end"}}]}

panel = {"type": "view", "layout": "border", "padding": 18, "spacing": 14, "cornerradius": 14, "background": SUBTLE,
         "constraints": {"grid": {"col": 1, "row": 0, "colweight": 1, "rowweight": 1}},
         "components": [
             {"constraints": {"region": "top"}, "type": "view", "layout": "border", "spacing": 10, "components": [
                 {"constraints": {"region": "left", "position": "centre", "size": {"width": 24, "height": 24}},
                  "id": "pIcon", "type": "imageview", "image": {"type": "symbol", "src": "airplane.departure"},
                  "contenttintcolour": "controlAccentColor"},
                 dict(label("pTitle", "Liftoff", 18, "semibold", wrap=True),
                      constraints={"region": "centre", "position": "left", "stretch": "horizontal"})]},
             {"constraints": {"region": "centre"}, "type": "view", "layout": "border", "spacing": 16, "components": [
                 # Wrapped text needs a set width: without one Alfred measures it as if narrower and leaves a gap
                 # under it. BODY_WIDTH is the panel's inner width, and the window can't get narrower than that.
                 dict(label("pBody", "", 13, None, "labelColor", wrap=True, selectable=True),
                      constraints={"region": "top", "position": "left", "size": {"width": BODY_WIDTH}}),
                 {"constraints": {"region": "centre"}, "type": "view", "layout": "stack",
                  "components": [form_box, fields_box, notes_box, log_box]},
                 {"constraints": {"region": "bottom", "stretch": "horizontal"}, "id": "progress", "type": "progress",
                  "progress": 0, "hidden": True}]},
             {"constraints": {"region": "bottom"}, "type": "view", "layout": "border", "components": [
                 dict(button("bLeft", ""), hidden=True, constraints={"region": "left"}),
                 {"constraints": {"region": "right"}, "type": "view", "layout": "inline", "spacing": 8, "components": [
                     dict(button("b1", ""), hidden=True), dict(button("b2", ""), hidden=True),
                     dict(button("b3", ""), hidden=True), dict(button("bPrimary", "", shortcut="⌘↩"), hidden=True)]}]}]}

steps_panel = {"type": "view", "layout": "border", "padding": 12, "cornerradius": 14, "background": SUBTLE,
               "constraints": {"grid": {"col": 0, "row": 0, "rowweight": 1}, "size": {"width": STEPS_W}},
               "components": [{"constraints": {"region": "top", "stretch": "horizontal"}, "type": "view",
                               "layout": "inline", "direction": "vertical", "spacing": 5,
                               "components": [step_row(i) for i in range(render.N_STEPS)]}]}

ui = {
    "bundleid": workflow.BUNDLE_ID,
    "iconpath": "../icon.png",
    "log": {"level": "warning", "internal": True},
    "pulse": {"src": "scripts/liftoff", "args": ["pulse"], "interval": 0, "intervalmode": "delay"},
    "window": {
        "title": "Liftoff",
        "size": {"width": WINDOW_W, "height": WINDOW_H},
        "minsize": {"width": WINDOW_W, "height": 640},
        "root": {
            "id": "root", "type": "view", "layout": "border", "padding": 16, "spacing": 14,
            "events": [{"triggers": ["preload"], "action": [script("init"), script("check", async_=True)]}],
            "components": [
                {"constraints": {"region": "top"}, "type": "view", "layout": "border", "spacing": 12, "components": [
                    {"constraints": {"region": "left", "position": "centre", "size": {"width": 44, "height": 44}},
                     "id": "hIcon", "type": "imageview", "image": {"type": "file", "src": "../icon.png"}},
                    {"constraints": {"region": "centre"}, "type": "view", "layout": "border", "spacing": 2, "components": [
                        dict(label("hTitle", "Liftoff", 20, "bold"),
                             constraints={"region": "top", "position": "left", "stretch": "horizontal"}),
                        dict(label("hSub", "", 12, None, "secondaryLabelColor"),
                             constraints={"region": "centre", "position": "left", "stretch": "horizontal"})]},
                    dict(button("hUpdate", ""), hidden=True, constraints={"region": "right", "position": "centre"}),
                    {"id": "ctx", "type": "textfield", "text": "", "hidden": True,
                     "constraints": {"region": "bottom", "size": {"width": 1, "height": 1}}}]},
                {"constraints": {"region": "centre"}, "type": "view", "layout": "flex", "spacing": 14,
                 "components": [steps_panel, panel]},
                dict(label("status", "", 12, None, "secondaryLabelColor"),
                     constraints={"region": "bottom", "position": "left", "stretch": "horizontal"}),
            ]},
    },
}


def fix(obj):
    return obj


def main():
    os.makedirs(os.path.join(UIDIR, "scripts"), exist_ok=True)
    with open(os.path.join(UIDIR, "ui.json"), "w") as f:
        json.dump(ui, f, indent=2, ensure_ascii=False)
    launcher = os.path.join(UIDIR, "scripts", "liftoff")
    with open(launcher, "w") as f:
        f.write('''#!/bin/zsh --no-rcs
# Runs Liftoff's engine (bundled in this workflow); its output is one Alfred UI JSON action.
engine="${0:A:h:h:h}/engine/run.py"
if ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
  printf '{"update":{"ids":{"pTitle":{"text":"Install the Command Line Tools"},"pBody":{"hidden":false,"text":"Liftoff runs on the Python that comes with Apple\\u2019s Command Line Tools. Install them by running  xcode-select --install  in Terminal (or install Xcode), then open Liftoff again."}}}}'
  exit 0
fi
exec /usr/bin/python3 -I "$engine" "$@"
''')
    os.chmod(launcher, 0o755)
    # The engine, without caches.
    dest = os.path.join(OUT, "engine")
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(os.path.join(REPO, "engine"), dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
    shutil.copy(os.path.join(HERE, "icon.png"), os.path.join(OUT, "icon.png"))
    old = {}
    try:
        old = plistlib.load(open(os.path.join(OUT, "info.plist"), "rb"))
    except Exception:
        pass
    info = workflow.build_info([], old)   # product keywords are added on the person's Mac
    with open(os.path.join(OUT, "info.plist"), "wb") as f:
        plistlib.dump(info, f, fmt=plistlib.FMT_XML)
    print("Wrote the Liftoff workflow to " + OUT)


if __name__ == "__main__":
    main()
