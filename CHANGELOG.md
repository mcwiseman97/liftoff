# Changelog

<!-- new versions go below this line -->

## 1.3.0 — 2026-12-14
- Releasing to your website now keeps the app's page current too: the version, date, and download link in its details file (JSON or a page's front matter) and the new notes at the top of its changelog, in the same commit. Set it in the new Website page step (npr or Settings), which finds the files next to the updates folder.
- Pulling a release back puts the app's page back to the previous release.
- Liftoff stops before a release if the page's files have changes you haven't committed, so they don't go live by accident.
- The setup window shows every step again; with a custom disk image, the last step (Review) was cut off.
- Settings always opens with the product as it's saved now. Before, it could reopen an earlier unsaved session, and Save would undo changes made since, like ones from Edit Settings File.

## 1.2.0 — 2026-12-13
- When you set up a product (npr), choose the standard disk image design or customize your own: background and text colors, a title and tagline, a ruled, dotted, or grid pattern, or your own picture, with Preview to see the window with your app's icon.
- On dark disk image colors, each icon sits on a light card, so Finder's black icon names stay readable.
- Products set up earlier: a disk image left in the starting dark blue moves to the standard design; one with your own colors or picture keeps them.

## 1.1.0 — 2026-12-12
- Publish to GitLab Releases (GitLab.com or your own GitLab, with glab) and to Codeberg, Forgejo, or Gitea Releases (with tea), with or without Sparkle in-app updates.
- While a build or publish runs, the window's header keeps showing the last release instead of "No release yet".
- When the update key is a file, the backup reminder asks you to keep a copy of that file (with Show File) instead of showing Keychain commands.

## 1.0.0 — 2026-12-11
- Set up any Mac app with npr (New Product Release): name it, pick its Alfred keywords, and choose how it's signed, updated, hosted, packaged, versioned, and saved.
- Each product's keywords and release window show its app's own icon.
- Each product's keyword opens its release window: check this Mac, version, notes, build, sign, notarize, publish, wait until it's live, and save the code.
- Publish to your website (git), GitHub Releases, S3 or Cloudflare R2, or a folder, with or without Sparkle in-app updates.
- Paid Apple Developer accounts (Developer ID and notarization) and free ones (ad hoc).
- Pull back a broken release, export redacted diagnostics, and update Liftoff from its window.
