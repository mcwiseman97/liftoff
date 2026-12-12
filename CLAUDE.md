# Liftoff

Alfred 6 workflow + Python (stdlib only) engine that builds, signs, notarizes, and publishes Mac app updates.
Read README.md first; it documents behavior and every setting.

- `engine/run.py` — entry point the Alfred window calls (init/check/pulse/act/job/status)
- `engine/liftoff/` — products (settings + defaults), xcode (build settings), versions, changelog, notes,
  sparkle (keys, appcast), build (archive/sign/verify/notarize), packaging (zip, dmg), hosts (git-site, github,
  s3, folder, none), state (session, job, releases, situation), pipeline (background jobs), checks (setup guide),
  flow (release screens), wizard (npr setup/settings), workflow (Alfred keywords), render (screen → Alfred JSON)
- `alfred/make_workflow.py` generates the window; `alfred/build.sh` → `dist/Liftoff.alfredworkflow`

Rules: every choice is a per-product setting with a default (never hard-code one person's way). Never run, ask for,
or store secrets: show the command for the person to run. Situation comes from facts, not saved steps.

Tests: `python3 -m unittest discover tests` and `python3 e2e/run_e2e.py` (throwaway sample app, local fake hosts,
notarization skipped; needs xcodegen and a Sparkle.framework via --sparkle). Run both after changes.

Alfred window layout (learned in the real window; the e2e tests don't see layout):
- Hidden components keep their space in every layout (border, inline, stack). Every fixed slot must fit at full
  size, and alternatives are layers of one `stack` (formBox, fieldsBox, notesBox, logBox), so only the tallest counts.
- Wrapped labels need a set width (`BODY_WIDTH`) or a set height, or Alfred measures them too tall and leaves gaps.
- A border region holds one component; put several in an inline view inside it.
- Check changes in the real window: install the workflow, copy `build/workflow/{engine,liftoff.alfredui}` into it, and
  open it with `osascript -e 'tell application id "com.runningwithcrayons.Alfred" to run trigger "open" in workflow
  "io.github.mcwiseman97.liftoff"'`. Drive it with the installed engine, not `build/`, which syncs keywords into its own copy.
