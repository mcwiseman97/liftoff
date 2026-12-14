"""Turns a screen (a plain dict from flow.py or wizard.py) into one Alfred UI JSON action.

The window (alfred/make_workflow.py) has fixed slots that screens fill or hide:
  header hTitle hSub hUpdate · steps s0..s16 (icon, title, meta) · panel pIcon pTitle pBody
  choices c0..c5 (button + detail label + check icon) · fields (label + text field) · notes (editable text) ·
  log (read-only text) · progress · status · buttons bLeft, b1, b2, b3, bPrimary

Alfred keeps the space of hidden parts, so the content area is a stack of layers, one shown at a time:
  formBox (choices, with fields f0..f4 under them) · fieldsBox (fields g0..g4 alone, at the top) · notesBox · logBox.
Buttons send both field sets; run.py takes whichever is filled (the hidden set is always empty).
"""

N_STEPS, N_CHOICES, N_FIELDS = 17, 6, 5
FIELD_SETS = ("f", "g")
BUTTONS = ["bLeft", "b1", "b2", "b3", "bPrimary"]

STEP_ICONS = {"done": ("checkmark.circle.fill", "systemGreenColor"), "now": ("arrow.right.circle.fill", "controlAccentColor"),
              "todo": ("circle", "tertiaryLabelColor"), "fail": ("xmark.circle.fill", "systemRedColor"),
              "wait": ("clock.fill", "systemOrangeColor"), "skip": ("minus.circle", "tertiaryLabelColor")}
TONES = {"accent": "controlAccentColor", "red": "systemRedColor", "green": "systemGreenColor",
         "orange": "systemOrangeColor", "secondary": "secondaryLabelColor"}


def render(sc):
    ids = {}
    ids["ctx"] = {"text": sc.get("ctx", "")}
    ids["hTitle"] = {"text": sc.get("header", "Liftoff")}
    ids["hIcon"] = {"image": {"type": "file", "src": sc.get("appicon") or "../icon.png"}}
    ids["hSub"] = {"text": sc.get("sub", ""), "colour": "systemRedColor" if sc.get("test") else "secondaryLabelColor"}
    ids["hUpdate"] = {"hidden": not sc.get("update"), "text": sc.get("update") or ""}
    ids["pIcon"] = {"image": {"type": "symbol", "src": sc.get("icon", "airplane.departure")},
                    "contenttintcolour": TONES.get(sc.get("tone", "accent"), "controlAccentColor")}
    ids["pTitle"] = {"text": sc.get("title", "")}
    ids["pBody"] = {"text": sc.get("body", ""), "hidden": not sc.get("body")}

    steps = sc.get("steps") or []
    for i in range(N_STEPS):
        if i < len(steps):
            st = steps[i]
            sym, tint = STEP_ICONS.get(st.get("state", "todo"), STEP_ICONS["todo"])
            ids["s%d" % i] = {"hidden": False}
            ids["s%d_icon" % i] = {"image": {"type": "symbol", "src": sym}, "contenttintcolour": tint}
            ids["s%d_title" % i] = {"text": st["title"],
                                    "colour": "labelColor" if st.get("state") not in ("todo", "skip") else "secondaryLabelColor"}
            ids["s%d_meta" % i] = {"text": st.get("meta", ""), "hidden": not st.get("meta")}
        else:
            ids["s%d" % i] = {"hidden": True}

    choices = (sc.get("choices") or [])[:N_CHOICES]
    fields = (sc.get("fields") or [])[:N_FIELDS]
    ids["formBox"] = {"hidden": not choices}
    ids["fieldsBox"] = {"hidden": bool(choices) or not fields}
    for i in range(N_CHOICES):
        if i < len(choices):
            c = choices[i]
            ids["c%d" % i] = {"hidden": False, "text": c["title"], "enabled": not c.get("disabled")}
            ids["c%d_row" % i] = {"hidden": False}
            ids["c%d_mark" % i] = {"image": {"type": "symbol", "src": "checkmark.circle.fill" if c.get("selected") else "circle"},
                                   "contenttintcolour": "controlAccentColor" if c.get("selected") else "tertiaryLabelColor"}
            ids["c%d_detail" % i] = {"text": c.get("detail", ""), "hidden": not c.get("detail")}
        else:
            ids["c%d_row" % i] = {"hidden": True}

    used = "f" if choices else "g"
    for s in FIELD_SETS:
        for i in range(N_FIELDS):
            if s == used and i < len(fields):
                f = fields[i]
                ids["%s%d_row" % (s, i)] = {"hidden": False}
                ids["%s%d_label" % (s, i)] = {"text": f["label"]}
                ids["%s%d" % (s, i)] = {"text": f.get("value", ""), "placeholder": f.get("placeholder", "")}
            else:
                ids["%s%d_row" % (s, i)] = {"hidden": True}
                ids["%s%d" % (s, i)] = {"text": ""}

    ids["notesBox"] = {"hidden": sc.get("notes") is None}
    if sc.get("notes") is not None:
        ids["notes"] = {"text": sc["notes"]}
    ids["logBox"] = {"hidden": sc.get("log") is None}
    if sc.get("log") is not None:
        ids["log"] = {"text": sc["log"]}
    ids["progress"] = {"hidden": sc.get("progress") is None, "progress": sc.get("progress") or 0}
    ids["status"] = {"text": sc.get("status", ""), "colour": TONES.get(sc.get("status_tone", "secondary"))}

    buttons = sc.get("buttons") or {}
    for b in BUTTONS:
        label = buttons.get(b)
        ids[b] = {"hidden": not label, "enabled": True, "text": label or ""}
    out = {"update": {"relayout": True, "ids": ids}}
    if sc.get("pulse") is not None:
        out["pulse"] = {"interval": sc["pulse"]}
    if sc.get("finish"):
        out = {"finish": {}}
    return out
