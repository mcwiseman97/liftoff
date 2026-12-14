#!/usr/bin/env python3
"""Liftoff's entry point. The Alfred window runs:

    run.py init                      fast first paint
    run.py check [force]             work out the screen (slow checks)
    run.py pulse                     while a job runs
    run.py act <ctx> <slot> <f0> <f1> <f2> <f3> <f4> <notes>
    run.py job <product> <name>      (detached background job)
    run.py selfcheck                 (background: look for a newer Liftoff)
    run.py status [product]          JSON, for scripts and tests

Each window command prints one Alfred UI JSON action. ctx is the product id, "new:<token>", or "edit:<id>".
"""

import json
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from liftoff.util import Fail, ensure_dirs, log  # noqa: E402
from liftoff import products, render, flow, wizard, workflow, state, jobs, selfupdate  # noqa: E402


def window_ctx(arg=""):
    return (arg or products.current() or "").strip()


def welcome():
    kw = workflow.new_keyword()
    d = wizard.start_new("welcome")
    return wizard.show(d)


def screen_for(ctx, how):
    """how: init | check | force | pulse."""
    if not workflow.keywords_match():
        workflow.sync_keywords()
    else:
        workflow.sync_icons()
    if ctx.startswith("new:") or ctx == "new":
        d = wizard.start_new(ctx)
        return wizard.show(d)
    if ctx.startswith("edit:"):
        p = products.get(ctx[5:])
        if not p:
            return welcome()
        d = wizard.draft()
        if wizard.resumable(d, ctx):
            return wizard.show(d)
        return wizard.start_edit(p)
    p = products.get(ctx)
    if not p:
        return welcome()
    if how == "init":
        j = state.job(p)
        if j.get("status") == "running":
            return flow.show_job(p, j)
        return flow.screen(p, None, icon="stethoscope", title="Checking this Mac",
                           body="%s, and where %s's releases go." % (", ".join(
                               ["the project"] + (["signing", "notarization"] if products.paid(p) else []) +
                               (["the update key"] if products.sparkle(p) else [])), p["app"]), steps=flow.marks(p, "check", "wait"), status="Checking…")
    if how == "pulse":
        j = state.job(p)
        if j.get("status") == "running":
            return flow.show_job(p, j)
        sc = flow.check(p)
        sc.setdefault("pulse", 0)
        return sc
    return flow.check(p, force=(how == "force"))


def main(argv):
    ensure_dirs()
    cmd = argv[0] if argv else "check"
    arg = lambda i: argv[i] if len(argv) > i else ""
    if cmd == "job":
        jobs.run_job(arg(1), arg(2))
        return
    if cmd == "selfcheck":
        selfupdate.check_now()
        return
    if cmd == "status":
        p = products.get(arg(1) or products.current())
        out = {"products": [q["id"] for q in products.all_products()], "current": products.current()}
        if p:
            try:
                out["situation"] = state.situation(p, offline_ok=True)
            except Fail as f:
                out["situation"] = {"problem": f.title}
            out.update(session=state.session(p), job=state.job(p), releases=state.releases(p))
        print(json.dumps(out, indent=1, default=str))
        return
    ctx = ""
    try:
        if cmd == "act":
            # A product screen's ctx is "<id>@<screen number>", so a click on a screen that's no longer current
            # (a background step moved on before the window redrew) is caught instead of running the new screen's button.
            raw, _, serial = arg(1).partition("@")
            ctx = window_ctx(raw)
            slot = arg(2)
            # f0..f4, notes, then g0..g4: only one field set is shown, and the hidden one is always empty.
            fields = [arg(3 + i) or arg(9 + i) for i in range(render.N_FIELDS)]
            notes = arg(8)
            if slot == "hUpdate":
                sc = selfupdate.install()
            elif ctx.startswith("new") or ctx.startswith("edit:") or not products.get(ctx):
                sc = wizard.act(ctx if (ctx.startswith("new") or ctx.startswith("edit:")) else "new:welcome",
                                slot, fields, notes)
            else:
                sc = flow.act(products.get(ctx), slot, fields, notes, serial=serial)
        else:
            ctx = window_ctx()
            sc = screen_for(ctx, {"init": "init", "pulse": "pulse", "check": "force" if arg(1) == "force" else "check"}.get(cmd, "check"))
    except Fail as f:
        p = products.get(ctx)
        sc = flow.problem(p, f) if p else {"title": f.title, "body": f.message, "icon": "exclamationmark.triangle.fill",
                                           "tone": "red", "header": "Liftoff"}
    except Exception as e:
        log(None, "error in %s %s: %s" % (cmd, ctx, traceback.format_exc()))
        sc = {"header": "Liftoff", "title": "Something went wrong", "icon": "exclamationmark.triangle.fill", "tone": "red",
              "body": "%s\n\nThe log has the details (~/Library/Logs/Liftoff). Close the window and open it again; if it "
                      "keeps happening, please report it with Export Diagnostics." % e, "ctx": ctx}
    if sc is None:
        return
    out = sc if ("update" in sc or "finish" in sc) and "title" not in sc else render.render(sc)
    sys.stdout.write(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
