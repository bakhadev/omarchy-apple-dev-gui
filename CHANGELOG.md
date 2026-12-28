# Changelog

All notable changes to Omarchy Apple Dev GUI. Versions follow [Semantic Versioning](https://semver.org);
each version is a git tag `vX.Y.Z`.

## Unreleased

- **Run on Simulator** (Swift and Flutter projects): build with `ship.sh --simulator`, or for Flutter with
  `x86sim dev flutter build --simulator`, install and launch in Apple's iOS Simulator
  running in WSL through [x86Sim](https://github.com/x86sim/x86sim), a separate program; its screen opens in the
  browser. Optional: **Maintenance → Set up Simulator…** installs a pinned x86Sim release (SHA-256 checked), has it
  download iOS from Apple and creates an iPhone; it first checks the free space of the drive that holds WSL. The
  simulator build goes to `xtool/simulator/`, so the iPhone build in `xtool/` stays. Flutter apps that mix CocoaPods and Firebase plugins
  get a workaround for x86Sim's `COCOAPODS` define (“unable to resolve module dependency: 'GoogleUtilities'”). x86Sim's Dozen driver in
  `~/.local/share/omarchy-gui/mesa` and FFmpeg in `…/ffmpeg`, when they are there, move drawing and video to the GPU.
  New Status line **Simulator**.
- **Compatibility check for omarchy-apple-dev.** The app builds nothing itself: it runs the omarchy-apple-dev scripts
  by name, passes them flags and imports `tools/asc.py` for the upload progress. A `git pull` of that repository
  could rename a script or change `asc.py`, and nothing noticed until a build failed halfway. The Status panel now
  has a **Compatibility** line: every script the app runs is there and executable, the flags it passes (`--device`,
  `--install`, `--bundle-id`, …) are still accepted, and `asc.py` still has `API`, `call(method, path, body)` and an
  `upload()` over urllib. Red means a build or upload is likely to fail.
- **The checked commit.** Each app version records the omarchy-apple-dev commit it was checked with (this version:
  `4ca7ba1` of 2026-12-24, 44 commits past v0.4.10, checked with a Validate of a Flutter app). The **omarchy-apple-dev** status line says when the checkout is newer or older
  than that, and how many files are changed locally (which makes **Update all…** skip `git pull`; the dialog now
  says so and how to stash them). **Update all…** names the checked commit before pulling.
- **Roll back omarchy-apple-dev** (Maintenance): return the checkout to the checked commit when a build broke after
  an update. `git reset --hard` on the branch, so “new commits” stays right and **Update all…** can go forward
  again; refused if the repository has local changes. Swift, xtool and the SDK are left as installed.
- **Upload progress with the new omarchy-apple-dev.** Since its #245, `asc.py` sends the parts of the .ipa from up
  to four threads at once. The progress counter was written for one: the parts are now counted under a lock,
  and a part sent again after a dropped connection gives back only its own bytes, so the percentage no longer
  jumps. A test runs the hooks against a fake parallel `asc.upload()`.
- Tests: every `$REPO/…` file and flag the code uses must be in the compatibility list, so a new dependency on
  omarchy-apple-dev cannot appear without the Status check covering it.

## 0.1.8 — 2026-12-12

- **Terminal** button (and **Ctrl+T**, and “Open terminal here” on right-click): a WSL shell opened in the selected
  project's folder, as the distro user from Settings. A Windows Terminal tab when it is installed, else a console
  window.

## 0.1.7 — 2026-12-12

- **Open project…** (Ctrl+O): add an existing project from any folder, in WSL or on a Windows drive, without copying
  it into the projects folder. It stays where it is; WSL still does all the building. A folder on a Windows drive can
  be copied into WSL instead (building from `/mnt/…` is slow). Opened projects are shown in blue; right-click one
  for Explorer, VS Code or **Remove from list** (the files stay). One that is not there now is shown gray.
- Files of a project on a Windows drive are read through the drive itself (`D:\…`), not through WSL.
- The projects list no longer shows an older scan's result when two scans overlap.
- **Task progress you can read.** The endlessly running bar (and the leftover green square when idle) is gone.
  Beside the log: the current stage of a build (“Package”, “Upload to App Store Connect”) and the elapsed time,
  also for a task reattached after a restart. A bar with a percentage appears when there is one to show: git clone
  and the upload to App Store Connect.
- **Upload progress for TestFlight and the App Store:** “Upload 41% · 3:47” and a bar while the .ipa is sent, then
  Apple's check of the upload as a stage. The build is made by ship.sh as before (signed with your Apple identity);
  the upload uses omarchy-apple-dev's own `asc.py` upload, with the bytes counted as they go. The log keeps every
  10%, not a hundred lines.
- **An upload survives a dropped connection.** Apple's upload servers reset the connection now and then, which
  failed the whole task after the build; the part is now sent again (up to 4 attempts).
- **Build number check sees uploads still in processing.** It looked only at finished builds, so a build that Apple
  was still processing passed the check and the upload was refused with HTTP 409 after the whole build. It now
  says so (“build 15 … is PROCESSING: it will appear without another upload”) and names the next free number.
- The menu bar is removed for now: the buttons already hold every command. Its keyboard shortcuts stay (Ctrl+N,
  Ctrl+S, F5, Ctrl+F, Ctrl+1…4, F1, Ctrl+Q).
- The app icon is gray instead of blue.
- **Sharp window and taskbar icon at any display scaling.** At 125% and other non-100% scales it was the 16 px
  image stretched and blurry: Tk always used the first image of the .ico. The .ico now has every size Windows asks
  for, and the window gets the exact one. One design at every size (the prompt, without the phone outline), so
  the title bar, the taskbar and the exe match.
- **Copy from the log.** Select text and press Ctrl+C (Ctrl+A selects everything; both work on a Russian layout too),
  or right-click: Copy, Select all, Copy all. With “Errors only” on, only the visible lines are copied. The log can
  no longer be edited by typing into it. The same goes for the History and Git history windows.
- **Bottom bar with the version and an Update button.** When GitHub has a newer release, “Version X is available —
  what's new” and **⬆ Update to X** appear at the bottom of the window (instead of a link in the Status panel).
  Update pulls a git checkout, or downloads the release's exe, checks its SHA-256, swaps it and restarts.

## 0.1.6 — 2026-12-01

- **New version check**: once a day (Settings, on by default) the app asks GitHub for the latest release and shows
  “⬆ Version X is out” in the Status panel, linking to the release page. Anonymous; offline is silent. **Check now**
  in Settings.
- **Task history** window (Maintenance → Task history, or **History…** above the log): the last 40 tasks with result
  and duration, the end of a task's log on click, the whole log on double-click. Replaces opening the folder.
- **Log search and filter**: **Find…** / Ctrl+F highlights every match (Enter / Shift+Enter / F3 to move, Esc to
  close); **Errors only** hides everything but errors and their task headers.
- **Menu bar**: File, Project, Tools, View and Help hold every command of the window, with shortcuts — Ctrl+N new
  project, Ctrl+S save project settings, F5 refresh status, Ctrl+F find, Ctrl+1…4 tabs, F1 guide, Ctrl+Q exit (also
  on a Russian keyboard layout). Task actions are disabled while a task runs, as the buttons are. Help → About.
- **App icon**: an iPhone with a terminal prompt (`>_`) on blue, in the exe, the title bar and the taskbar; a simpler
  `>_` at 16 and 24 px. `assets/icon.ico`, drawn by `tools/make_icon.py`.
- `launcher.py` bundles `urllib.request` (for the version check); with an older exe the check is just unavailable.

## 0.1.5 — 2026-12-01

- Errors no longer vanish: an exception in a button handler or a background thread goes to the log with its
  traceback and shows a message, instead of the button silently doing nothing (the exe has no console). One failing
  step also no longer stops the log from updating.
- The window no longer freezes while WSL wakes up: the check for a running toolchain update or Flutter setup before
  Run, Validate, Export, Distribute, Update, Repair and Set up Flutter runs in the background (it could take up to
  30 s). The app's own `git pull` in “Update all…” and the key permissions after “Choose .p8…” also run in the
  background.
- Sharp on high-DPI screens: the app declares itself DPI aware, so Windows no longer stretches a blurry 96-DPI
  bitmap at 125–150 % scaling. The window size scales with the DPI and stays on the screen.
- Settings are written atomically (temporary file, then swapped in): an interrupted write can no longer leave
  a half-written config. An unreadable config is kept as `config.json.bak` and the log says so, instead of the
  settings (App Store Connect key, build options) being silently reset.
- Status, “Swift patches”: reads the xcspec values themselves instead of counting `*.orig` files. A `swift-bin`
  reinstall puts the stock xcspecs back but leaves the `.orig` copies, so the row said “in place” while the patches
  were gone (and localized `.strings` would not build). It now says how many of the three are in place.
- “Repair” also sets those xcspec values as root: `install-toolchain.sh` only warns about them when the toolchain is
  root-owned (AUR `swift-bin` in `/usr/lib/swift`), so neither Repair nor Update could restore them before.
- App icon: transparency is also removed from palette PNGs (`tRNS`) and from grey or RGB PNGs with a transparent
  colour, which the App Store rejects as well (ITMS-90717); before, only an alpha channel was. Colour-space chunks
  (`sRGB`, `iCCP`, `gAMA`, `cHRM`) and `pHYs` are kept.
- “VS Code” starts `code` without a shell: a path with `&`, `|` or `%` can no longer run another command.
- Tests: `pytest` (73 tests: paths, bash quoting, `usbipd list` parsing, icon flattening with every PNG filter,
  build numbers and the pubspec `sed`, settings, Swift xcspec check/apply). `python -m pytest` from the repository
  root. `build.ps1` runs them first and builds nothing when one fails (`-SkipTests` to build anyway).

## 0.1.4 — 2026-11-29

- Code split: `app.py` (2775 lines) is now the entry point with the window and tabs (~620 lines); the rest moved to
  the `ogui/` package — config, helpers, icons, WSL scripts, and one mixin module per area (jobs, status,
  maintenance, projects, new project, distribute, App Store Connect). No behavior changes; method bodies are moved
  unchanged. Updating by `git pull` next to the exe keeps working, also with older exes.
- Unused imports removed.

## 0.1.3 — 2026-11-27

- Projects tab: a **Build** row chooses the build number (CFBundleVersion) for Validate, Export and Distribute:
  pubspec (the `+N` of pubspec.yaml; the default for Flutter projects), manual, or date (auto, the previous behavior;
  still the default for Swift projects). **+1** raises it.
- Before an upload the build number is checked against App Store Connect: a number already used for the same
  version stops the task at once (instead of after the whole build and upload) and names the next free one.
- After a successful upload the build number is raised by 1 (pubspec mode writes pubspec.yaml).

## 0.1.2 — 2026-11-27

- Projects tab: the project settings column scrolls (scroll bar, mouse wheel) when the window is too short for it.
  On small screens, with high DPI scaling or with the status details open, its bottom buttons (Distribute:
  TestFlight / App Store, App log, Crash reports) were cut off and unreachable.
- At start the split between the tabs and the log gives the tabs the height that column needs (the log keeps
  at least 110 px; the default window is 60 px taller), so it shows every project action without scrolling.

## 0.1.1 — 2026-11-27

- Flutter builds: plugin xibs the Linux ibtool cannot compile are left out before the build when the app does
  not use the feature they serve (google_mobile_ads native ad templates, `GADT*TemplateView.xib`), instead
  of failing in CompileXIB. Backups go to `~/.local/share/omarchy-gui/xib-backup`; an app that uses
  `NativeTemplateStyle` stops with an explanation.

## 0.1.0 — 2026-11-27

First public release.

- Windows GUI for omarchy-apple-dev in WSL: Swift (xtool) and Flutter projects.
- Projects: create (Flutter, Swift), clone from git, copy from a Windows or WSL folder; Bundle ID, version,
  display name, 1024×1024 icon with automatic alpha removal, “No custom encryption” flag, git history.
- Xcode-style actions: Run on iPhone, Validate (offline), Export .ipa (App Store Connect / Development),
  Distribute: TestFlight, Distribute: App Store (upload, wait for processing, version, build, What's New).
- App Store Connect: API key setup, builds list with processing and TestFlight status, Prepare for review.
- iPhone: usbipd attach, live app log, crash reports with symbolication.
- Flutter: flavor and separate `--dart-define` sets for the iPhone and for App Store builds; works around
  plugin-less apps (missing `.flutter-plugins-dependencies`).
- Background tasks that survive closing the window, with retries, a download watchdog and Windows notifications.
- Status panel with a one-line summary, WSL background job detection that blocks conflicting actions.
- Maintenance: Update all (keeps a patched usbmuxd-wsl), Repair, Set up Flutter, task logs.
- Build number set automatically (UTC date-time) on Distribute and Export.
