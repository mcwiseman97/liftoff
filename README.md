# Liftoff

Build, sign, notarize, and publish updates of your Mac apps from Alfred, the way **you** like to do it.

<p align="center"><img src="docs/images/release-notarizing.png" width="760" alt="Liftoff's release window building Driftwood 1.4.1: the steps on the left, and the log while Apple notarizes the disk image"></p>

<p align="center"><sub>The screenshots show Driftwood, a made-up app, released by a made-up developer.</sub></p>

Type `npr` (New Product Release) to set up an app. You give it a name and keywords, like "Build Driftwood" opened with `bd`, and answer one question per screen. Make as many products as you have apps; each one keeps its own choices. Each product's keywords and window show its app's own icon (from the project's AppIcon asset catalog or Icon Composer file, then from each build).

After that, the product's keyword opens its release window:

1. **Check this Mac.** Liftoff checks the certificate, notarization login, update key, hosting, and git. Each problem comes with a plain fix and buttons to help.
2. **Version.** Pick fix, feature, or big change. The version and build are filled in for you.
3. **Release notes.** Write them, start from your commit messages, or have Claude draft them.
4. **Build, sign, notarize.** Archive, sign, check the signature, notarize, and staple. Liftoff then makes the zip and disk image and writes the appcast.
5. **Publish** to your website, GitHub, GitLab, or Codeberg/Forgejo/Gitea Releases, S3/R2, or a folder. Liftoff asks first, unless you told it not to.
6. **Live.** Liftoff waits until the public URLs actually serve the appcast *and* every file at its right size.
7. **Save code.** Commit, tag, and push, or less, as you choose.

<table>
<tr>
<td><img src="docs/images/release-version.png" alt="Version: pick fix, feature, or big change; 1.3.0 becomes 1.4.0, build 15"></td>
<td><img src="docs/images/release-notes.png" alt="Release notes drafted by Claude from the changes since 1.3.0"></td>
</tr>
<tr>
<td align="center"><b>Version.</b> Fix, feature, or big change, filled in from the last release.</td>
<td align="center"><b>Release notes.</b> Claude's draft, ready to edit.</td>
</tr>
<tr>
<td><img src="docs/images/release-publish.png" alt="Publish Driftwood 1.4.0? The zip and disk image, signed with Developer ID, notarized, and stapled"></td>
<td><img src="docs/images/release-live.png" alt="Driftwood 1.4.0 is live on GitHub Releases, with its download links and the v1.4.0 tag"></td>
</tr>
<tr>
<td align="center"><b>Publish.</b> What's built, how it's signed, and where it goes.</td>
<td align="center"><b>Live.</b> Checked at the public URLs, with the code tagged.</td>
</tr>
</table>

Long steps keep going if you close the window. If something fails, fix it and open the window again: Liftoff works out where things stand from the project, the host, and git, and picks up from there.

## What you need

- macOS with **Alfred 5 or 6 and the Powerpack**. The release window uses Alfred's UI windows.
- **Xcode.** Its Command Line Tools provide the `python3` Liftoff runs on.
- An Xcode project (`.xcodeproj` or `.xcworkspace`, including CocoaPods, XcodeGen, and Tuist projects) that builds a Mac app.
- Depending on your choices:
  - a paid Apple Developer account (for Developer ID and notarization)
  - [Sparkle 2](https://sparkle-project.org) in your app (for in-app updates)
  - [`gh`](https://cli.github.com) (for GitHub Releases)
  - [`glab`](https://gitlab.com/gitlab-org/cli) (for GitLab Releases)
  - [`tea`](https://gitea.com/gitea/tea) (for Codeberg, Forgejo, or Gitea Releases)
  - the `aws` CLI (for S3/R2)
  - [Claude Code](https://claude.com/claude-code) (for drafted notes)

## Install

Download `Liftoff.alfredworkflow` from the [latest release](https://github.com/mcwiseman97/liftoff/releases/latest) and double-click it. Alfred asks before installing. Then type `npr`.

Liftoff updates itself: when a new version is out, the window's header shows a button for it. Your products' settings live outside the workflow, so updating keeps them.

## Setting up a product (npr)

Every answer is a setting you can change later (the product window's Settings button) or edit by hand (see [Settings file](#settings-file)).

<table>
<tr>
<td><img src="docs/images/setup-name.png" alt="Name and keywords: Build Driftwood, opened with bd or build driftwood"></td>
<td><img src="docs/images/setup-signing.png" alt="Signing: Xcode's Developer ID export or Liftoff signs it, with the Team ID and notarization login"></td>
</tr>
<tr>
<td align="center"><b>Name and keywords.</b> Read from the project; the window takes the app's icon.</td>
<td align="center"><b>Signing.</b> Xcode's export, or Liftoff signs it with your certificate.</td>
</tr>
<tr>
<td><img src="docs/images/setup-hosting.png" alt="Where do releases go: your website, GitHub Releases, S3 or Cloudflare R2, a folder, or nowhere"></td>
<td><img src="docs/images/setup-review.png" alt="Review: every choice for Build Driftwood before it's created"></td>
</tr>
<tr>
<td align="center"><b>Hosting.</b> Your website, GitHub Releases, S3/R2, or a folder.</td>
<td align="center"><b>Review.</b> Every choice at a glance before you create it.</td>
</tr>
</table>

| Screen | Your choices |
| --- | --- |
| Project | The folder with your Xcode project. Liftoff finds the project or workspace and the scheme, and asks if there's more than one. |
| Name and keywords | What Alfred shows ("Build Driftwood") and any number of keywords (`bd, build driftwood`). Liftoff refuses a keyword another installed workflow already uses. |
| Apple account | **Paid**: Developer ID and notarization, so people open the app with no warning. **No paid account**: signed ad hoc and not notarized, so people approve it once in System Settings › Privacy & Security; Sparkle updates still work. **Mac App Store**: Liftoff explains how to release it with Xcode instead. |
| Signing (paid) | **Xcode's Developer ID export** (uses your account in Xcode; needed for provisioning profiles), or **Liftoff signs it** with your certificate, every nested piece inside out. Plus your Team ID and the name of your notarization login. |
| Updates | In-app updates with Sparkle (notes in the update window, as a linked page, or none), or **downloads only**. |
| Update key | Sparkle's private key in your **login Keychain** (any account name) or in a **file**, for example on an encrypted drive or shared with a team. |
| Hosting | **Your website** (a git repo Liftoff commits to and pushes), **GitHub Releases**, **GitLab Releases**, **Codeberg, Forgejo, or Gitea Releases**, **S3 or Cloudflare R2**, **a folder** (a synced drive or mounted server), or **nowhere** (just build). |
| Disk image | **Standard design** (a light window with the app's name, an arrow, and "Drag … to Applications"), **Customize it** (the next screen: background colors, text colors, a title and tagline, a plain, ruled, dotted, or grid pattern, or your own picture, with **Preview** to see it with your app's icon), **plain**, or **none**. Also the file name (`{app}-{version}`) and volume name. Finder writes icon names in black, so dark designs put a light card behind each icon. |
| Version numbers | Semantic (`1.4.2`), calendar (`2026.12.1`), or you type it. |
| Build numbers | One more each release, today's date (`2026121101`), the git commit count, or you type it. Liftoff always checks the build goes up, because Sparkle compares build numbers. |
| Release notes | Claude drafts them, they start from commit messages, or you write them. Also an optional changelog file, its heading format, and guidance for Claude's tone. |
| After release | Commit, tag, and push; commit and tag; or leave git to you. Either commit only the files Liftoff changed or everything. Also the tag format, commit message, and remote. Pushing is plain `git`, so any host works: GitHub, GitLab, Codeberg, Forgejo, Gitea, Bitbucket, or your own server. |
| Extras | Ask before publishing, or publish as soon as it's built. Commands to run before building (tests, `xcodegen generate`) and after the release is live (a Homebrew cask bump, a dSYM upload). The live check's time limit. |

### Hosting notes

- **Your website (git).** The site's repo can be on any git host. Give the site's repo, the folder for updates (zip, appcast, notes), and its public address, plus optionally a separate folder for the disk image. If your site has a build step (Astro, Next, Hugo, a `build.mjs`), it must copy those folders into the built site. The live check catches it when it doesn't. If the site has a page for the app, the **Website page** step keeps it current: each release sets the version, date, and download link in its details file (JSON like `app.json`, or a page's YAML/TOML front matter; only fields already there change, so the rest keeps its formatting) and adds the release notes to the top of its changelog, in the same commit. Pulling a release back puts the page back too.
- **GitHub Releases.** Each version becomes a release on the app's repo. The appcast is attached to every release, and the app reads `https://github.com/<owner>/<repo>/releases/latest/download/appcast.xml`. The appcast can also be a file in the repo served by GitHub Pages. In-app updates need a **public** repo. Liftoff creates each release as a draft, uploads everything, then publishes it, so "latest" never points at half a release.
- **GitLab Releases.** The same on GitLab.com or your own GitLab (subgroups too), through `glab` signed in with `glab auth login`. The app reads `https://gitlab.com/<group>/<project>/-/releases/permalink/latest/downloads/appcast.xml`. GitLab has no draft releases, so `glab` uploads every file first and then makes the release with all of them at once; pulling a release back deletes it (its tag stays). Files go up as project uploads, which GitLab.com limits to 100 MB each. In-app updates need a **public** project.
- **Codeberg, Forgejo, or Gitea Releases.** The same on Codeberg or your own Forgejo or Gitea server, through `tea` signed in with `tea login add`. The app reads `https://codeberg.org/<owner>/<repo>/releases/download/latest/appcast.xml`. Like GitHub, each release is made as a draft, filled, then published. In-app updates need a **public** repo.
- **S3 / R2.** Liftoff uploads with `aws s3 cp` using a profile you set up yourself (`aws configure --profile name`); it never sees the keys. Update files are uploaded first and the appcast last. The appcast and `latest.json` get `Cache-Control: no-cache`; versioned files are cached forever.
- **A folder.** Liftoff copies the files there. If the folder is on the web, give its address for in-app updates and the live check.

Every host gets a `latest.json` next to the appcast describing the newest release. Liftoff reads it to learn what's out, and you can use it on your download page.

### The first Sparkle version

An app without Sparkle can't update itself into having it. People who have an older copy need to download the first Sparkle version by hand once; after that, updates arrive in the app.

## The setup checks

Before every release (and right after you create a product), Liftoff checks:

- **Xcode and the project.** Xcode is ready, the project and scheme are found, and the build settings are readable.
- **Developer ID certificate** (paid). If you're the Account Holder, Xcode makes it. If you're on someone else's team, only the Account Holder can create it: ask them for a `.p12` export and double-click it to import.
- **Notarization login** (paid). Liftoff shows the `xcrun notarytool store-credentials` command for an app-specific password or an App Store Connect API key. You run it in Terminal; notarytool asks for the secret and keeps it in your keychain.
- **Sparkle.** Sparkle is in the app, the app's `SUFeedURL` matches where this product publishes, the update key exists, and the app's `SUPublicEDKey` matches it.
  - Liftoff never makes a new key when the app already has one, because that would strand everyone who has the app.
  - It shows you the `generate_keys` commands to create, export (back up), and import a key.
  - It reminds you to keep a backup until you say you have one.
- **Sandboxed apps.** Sparkle's `SUEnableInstallerLauncherService` and mach-lookup entitlements are in place.
- **The host.** The website repo, the `gh`, `glab`, or `tea` sign-in and repo access, or the bucket can be reached.
- **Git.** Your remote is set up, Claude Code is installed (if Claude drafts the notes), and Finder access is allowed (for designed disk images).

Commands that involve a password, key, or token are always shown for **you** to run. Liftoff never asks for, stores, or sends secrets.

## Robustness

- **Truth from facts.** Liftoff works out where a release stands from the project's version, what the host serves, Liftoff's own records, and git. It never relies on a saved "current step", so it resumes correctly after any failure, a restart, or switching hosts.
- **One step at a time.** A lock per product stops two windows from releasing at once. Before publishing, Liftoff checks that nobody published a newer build from somewhere else.
- **Signature gates.** Every build must pass `codesign --verify --deep --strict`. Paid builds must also show:
  - Developer ID for your team
  - the hardened runtime and a secure timestamp
  - after notarization, Gatekeeper's `source=Notarized Developer ID`

  If Xcode's export leaves Sparkle's helpers signed ad hoc, Liftoff signs them again.
- **The built app is checked** before it's notarized: its version matches the release, it includes Sparkle, `SUFeedURL` and `SUPublicEDKey` are right, and the sandbox lets Sparkle install updates.
- **Notarization picks up where it was.** If Apple is slow, the submission is kept, and Build Again waits for it without rebuilding. A rejection lists Apple's reasons.
- **The feed only lists files that exist.** Update files are published before the appcast. The live check fetches the appcast and `latest.json` with cache-busting and asks for every file's size. If the site's deploy fails or a CDN serves something stale, you hear about it.
- **Pull back.** A broken release can be taken out of the appcast and `latest.json` (on GitHub, the release goes back to a draft). The next version Liftoff suggests is still above the pulled one.
- **Export Diagnostics** saves a zip of logs, settings, and tool versions to your Desktop with email addresses, tokens, keys, and home folder names removed. Nothing is sent anywhere.

## Privacy

Liftoff sends nothing about you anywhere. It talks only to:

- Apple (notarization)
- your host
- GitHub's API, once a day, to see whether a new Liftoff is out

**Drafting notes with Claude** sends the release's commit messages and code changes to Anthropic through Claude Code. The notes screen says so, and you can choose commit messages or writing them yourself instead.

## Settings file

Each product is `~/Library/Application Support/Liftoff/products/<id>.json`. Settings Liftoff doesn't ask about on screen:

| Key | Default | Meaning |
| --- | --- | --- |
| `project.configuration` | `Release` | Build configuration to archive. |
| `project.xcode` | — | An `Xcode.app` to use instead of the selected one (for example a beta). |
| `account.identity` | — | Certificate name or SHA-1 for "Liftoff signs it". Empty means the team's first Developer ID Application certificate. |
| `updates.keep` | `10` | How many releases the appcast lists. |
| `host.keep` | `3` | How many releases' files stay on a website or folder host. Git history keeps the rest. |
| `host.git_site.message` | `Release {app} {version}` | The website commit message. |
| `host.git_site.page_file` | (empty) | The app's page details in the site repo, like `apps/myapp/app.json`. Its `version`, `updated`/`date`, and `download` fields follow each release. |
| `host.git_site.page_changelog` | (empty) | The page's changelog in the site repo, like `apps/myapp/changelog.md`. |
| `host.github.title` | `{app} {version}` | GitHub release title. |
| `host.s3.region` | — | Region passed to `aws`. |
| `notes.heading` | `## {version} — {date}` | Changelog heading. New entries go below `<!-- new versions go below this line -->` if your changelog has that line. |
| `git.remote` | `origin` | The remote to push to. |
| `live_timeout` | `600` | Seconds to wait for the host to serve a release. |

Templates understand `{app}`, `{version}`, `{build}`, `{date}`, and in commit messages `{first_note}` and `{notes_count}`.

After-release commands get these environment variables:

- `SHIP_APP`, `SHIP_VERSION`, `SHIP_BUILD`
- `SHIP_ZIP_URL`, `SHIP_DMG_URL`, `SHIP_FEED_URL`
- `SHIP_NOTES`
- `SHIP_FILES` (the folder with the release's files)

Logs are in `~/Library/Logs/Liftoff/<product>/`.

## Not supported (yet)

Liftoff tells you plainly when it finds these:

- Mac App Store releases
- Electron, Tauri, and Flutter apps
- Swift-package-only apps without an Xcode project
- `.pkg` installers
- release branches that only accept pull requests
- Sparkle beta channels, phased rollouts, and delta updates
- FTP hosting
- Raycast

The before-build and after-release commands cover many custom needs in the meantime.

## Developing Liftoff

```bash
python3 -m unittest discover tests
```

```bash
python3 e2e/run_e2e.py --sparkle /path/to/Sparkle.framework
```

```bash
alfred/build.sh
```

- `engine/` is the whole engine, in Python with only the standard library. `engine/run.py` is what the Alfred window calls.
- `alfred/make_workflow.py` generates the window. `alfred/build.sh` makes `dist/Liftoff.alfredworkflow`.
- `e2e/run_e2e.py` runs a throwaway sample app through setup and releases to every kind of host. Everything stays in a temporary folder:
  - a local web server stands in for the internet
  - fake `gh`, `glab`, `tea`, and `aws` tools stand in for GitHub, GitLab, Codeberg, and S3
  - notarization is skipped
  - nothing is published, pushed to a real repo, or installed in Alfred

  It needs XcodeGen (`brew install xcodegen`) and a Sparkle.framework, given with `--sparkle`.
- A `test.env` file in Liftoff's settings folder turns on test mode (see `engine/liftoff/util.py`). The window then says TEST MODE.

## License

[MIT with the Commons Clause](LICENSE). You can use Liftoff for any app, including paid ones, copy it, and change it; keep the license notice and credit. You can't sell Liftoff itself or a paid service built on it. Because of that condition, Liftoff is source-available rather than "open source" in the OSI sense.

Liftoff bundles Sparkle's `sign_update` and `generate_keys` tools (MIT, © the Sparkle Project; see `engine/sparkle/LICENSE`).
