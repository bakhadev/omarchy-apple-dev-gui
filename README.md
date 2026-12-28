# Omarchy Apple Dev GUI

**Build, run and ship iOS apps from Windows — no Mac.**
A Windows desktop app for [omarchy-apple-dev](https://github.com/joshuaswarren/omarchy-apple-dev), the toolchain that
builds iOS apps on Linux. Omarchy Apple Dev GUI runs it inside WSL and gives you buttons for everyday work: create
a project, run it on your iPhone, validate it, export an `.ipa`, and distribute it to TestFlight and the App Store.

[Русская версия](README.ru.md)

![Omarchy Apple Dev GUI: projects, project settings and the Xcode-style actions](docs/screenshot.png)

![Run on Simulator: a Flutter app in Apple's iOS Simulator, on x86Sim's page in the browser](docs/simulator.png)

> **Unofficial.** This project is not affiliated with omarchy-apple-dev or with Apple. It only drives the
> omarchy-apple-dev scripts; all building, signing and uploading is done by them.
>
> **Run on Simulator** is the work of [x86Sim](https://github.com/x86sim/x86sim), a separate project that runs Apple's
> iOS Simulator on Linux. This app only installs it on request and calls it.

## Features

- **Projects**: Swift/SwiftUI (xtool) and Flutter projects. Create, clone from GitHub, or copy from a folder. Edit
  Bundle ID, version, display name and app icon (1024×1024 PNG; transparency removed automatically).
- **Xcode-style actions**: ▶ Run on iPhone · ✓ Validate (offline) · Export .ipa (App Store Connect or Development) ·
  ⬆ Distribute: TestFlight · ⬆ Distribute: App Store (upload, wait for Apple's processing, create the version,
  attach the build, fill in “What's New”; you press “Add for Review” on the website yourself).
- **App Store Connect**: builds list with Apple processing and TestFlight status, “Prepare for review” for an
  uploaded build, API key setup.
- **Run on Simulator** (optional, Swift and Flutter): the iOS Simulator in WSL, by
  [x86Sim](https://github.com/x86sim/x86sim), shown in your browser.
- **Debugging on the iPhone**: live app log, crash reports pulled and symbolicated.
- **Flutter**: flavor and two sets of `--dart-define` (one for the iPhone, one for the App Store builds).
- **Background tasks**: builds and updates run in WSL independently of the window — close it and the task goes on;
  the next start shows its progress or result. Stalled downloads are restarted automatically. A Windows
  notification tells you when a long task ends.
- **Status at a glance**: WSL, Swift, xtool, iOS SDK, Apple sign-in, iPhone, Flutter, running background jobs.
- **Maintenance**: update omarchy-apple-dev and its toolchain, repair, set up Flutter for iOS, git history.

## Requirements

| What | Why |
|---|---|
| Windows 10/11 with WSL 2 | omarchy-apple-dev runs in a Linux distro |
| An Arch Linux WSL distro with **omarchy-apple-dev installed** | the actual toolchain (see below) |
| Passwordless `sudo` in that distro | the app runs scripts without a terminal, so `sudo` cannot ask for a password |
| [usbipd-win](https://github.com/dorssel/usbipd-win/releases) | to pass the iPhone from Windows to WSL (Run, logs, crash reports) |
| Apple Developer account | signing; a paid account for TestFlight and the App Store |
| App Store Connect API key (`.p8`) | Distribute, Export, builds list |
| Optional: Flutter in `~/flutter` inside WSL | Flutter projects (Linux Flutter, not the Windows one) |

### Setting up the WSL side (once)

1. Install an Arch Linux distro: `wsl --install -d archlinux`, create a user, enable systemd.
2. Allow `sudo` without a password for your user (for example a file in `/etc/sudoers.d/` with
   `youruser ALL=(ALL) NOPASSWD: ALL`). Understand what this means before doing it.
3. Clone omarchy-apple-dev to `~/omarchy-apple-dev` and run `./install-toolchain.sh` (follow its README:
   it needs the iOS SDK from an Xcode download and an Apple sign-in with `xtool auth`).
4. For the iPhone over USB, install usbipd-win on Windows. **Known issue:** with the stock `usbmuxd` 1.1.1 installs
   over USB/IP fail with `muxError` (the device log says “message was too large (65536 bytes, max = 65535)”).
   A `usbmuxd` built from upstream git with a smaller `USB_MTU` (for example 49151) fixes it. The Status panel shows
   which one you have.
5. For Flutter: clone Linux Flutter into WSL, e.g. `git clone -b stable https://github.com/flutter/flutter.git ~/flutter`,
   then press **Maintenance → Set up Flutter…** in the app (downloads ~7 GB once per Flutter version).

## Installation

1. Download `OmarchyAppleDevGUI.exe` from [Releases](https://github.com/bakhadev/omarchy-apple-dev-gui/releases)
   (optionally check it against the `.sha256` file).
2. Run it. The exe is not code-signed, so Windows SmartScreen may warn: **More info → Run anyway**.
3. On the **Settings** tab check the WSL distro, user, the omarchy-apple-dev folder and your projects folder.
4. On the **App Store Connect** tab press **Choose .p8…** (Key ID and Issuer ID are filled in from `xtool auth`).

## Quick start

1. **New project…** → Flutter or Swift → name and Bundle ID.
2. Set the version, display name and a 1024×1024 icon → **Save**.
3. Plug in the iPhone, unlock it, tap “Trust” → **▶ Run on iPhone**.
4. **✓ Validate** to check the build against the App Store rules without sending anything.
5. Create the app record once on the App Store Connect website (Apps → + → New App, same Bundle ID).
6. **⬆ Distribute: TestFlight** — or **⬆ Distribute: App Store** to also prepare the version for review.

## Guide: what each button does

Shortcuts: **Ctrl+N** new project, **Ctrl+O** open project, **Ctrl+S** save project settings, **Ctrl+T** terminal in the project folder, **F5** refresh status,
**Ctrl+F** find in the log, **Ctrl+1…4** switch tabs, **F1** this guide, **Ctrl+Q** exit.

### Status panel
One line “Tools”: ✓ all good, ⚠ a problem (details open by themselves). **Details ▾** shows every check:
green is fine, yellow is a note, red needs fixing.
- **Refresh** — check WSL, the tools and the iPhone again.
- **Connect iPhone** — pass the phone from Windows to WSL with usbipd (asks for administrator rights the first
  time). The phone must be unlocked and trust the computer.
- **Maintenance…** — go to the Maintenance tab.
- **WSL background** — an update or install running in WSL now, even one not started from the app. While it runs,
  builds and maintenance are blocked.
- **omarchy-apple-dev** (Details) — the checkout's commit, new commits on the server, whether it is newer or older
  than the commit this app version was checked with, and locally changed files (they make `git pull` refuse).
- **Compatibility** (Details) — whether the omarchy-apple-dev scripts the app runs, the flags it passes and the
  `tools/asc.py` functions it imports are still there. Red after an update of omarchy-apple-dev means a build or
  upload is likely to fail: use **Roll back omarchy-apple-dev** on the Maintenance tab.

### Projects tab
The list shows every project in the projects folder: Swift (`xtool.yml`) and Flutter (`pubspec.yaml` + `ios/`),
and the projects added with **Open project…** (in blue).
- **New project…** — create Flutter or native Swift, clone from GitHub, or copy a folder (from a Windows drive or
  WSL) into the WSL projects folder.
- **Open project…** — add an existing project from any folder, in WSL (`\\wsl.localhost\…`) or on a Windows drive
  (`D:\…`), without copying it. Pick the project or a folder above it. For a Windows drive you are offered to copy it
  into WSL instead: building from `/mnt/…` is slow and can break on file permissions. Right-click a project in the
  list: open it in Explorer, VS Code or a terminal, or **Remove from list** (the files stay). An opened folder that is not there
  now (a drive not connected) is shown gray until it is back or removed.
- **Git history** — the project's commits; click one to see its changes; git pull.
- **VS Code / Project folder / Terminal / Build folder** — open the project in VS Code (Remote-WSL), in Explorer, a
  WSL terminal in the project folder (a Windows Terminal tab if it is installed, else a console window; **Ctrl+T**),
  or the build output (Swift `xtool/`, Flutter `build/ios-linux/`).

Project settings (**Save** writes them to the project files):
- **Bundle ID** — e.g. `com.company.app`; must match the App Store Connect record (`com.example.*` is not accepted).
- **Version** — marketing version (1.0, 1.2.3); “last built” shows the build number of the newest build on disk.
- **Build** — the build number (CFBundleVersion) for Validate, Export and Distribute: **pubspec** (the `+N` of
  `version: 1.0.0+N`, the default for Flutter), **manual** (typed here) or **date (auto)** (UTC date and time, never
  repeats). **+1** raises it (in pubspec mode it writes `pubspec.yaml`). Before an upload the number is checked
  against App Store Connect, so a number already used for this version stops at once with the next free one; after
  a successful upload it is raised by 1.
- **Display name** — the name under the icon.
- **Icon** — a 1024×1024 PNG; transparency is removed.
- **No custom encryption** — writes `ITSAppUsesNonExemptEncryption = NO`, so TestFlight builds don't wait for the
  export compliance question. Leave it off if the app uses non-standard encryption itself.
- **Flutter** block (Flutter projects): **Flavor**; **dart-define: iPhone** for Run; **dart-define: App Store** for
  Validate, Export and Distribute. Space-separated `KEY=VALUE`; read in Dart with `String.fromEnvironment('KEY')`.

Actions (named as in Xcode):
- **▶ Run on iPhone** — build and install on the connected phone; “then log” opens the app log afterwards.
- **▶ Run on Simulator** — build the project for the iOS Simulator, start the simulated iPhone, install and launch;
  its screen (x86Sim's page) opens in the browser. Needs **Maintenance → Set up Simulator…** once. The build is in
  `xtool/simulator/` (Flutter: `build/ios-linux-sim/`, debug mode, with the flavor and the iPhone set of
  `--dart-define`). The first build of a Flutter app with many plugins is long. Stop the device on that page to free
  its memory.
- **✓ Validate (offline)** — like Xcode's Validate App, but without contacting Apple: build the `.ipa` as for the
  store and check it against ~40–50 App Store rules (Info.plist, icon, architecture, signature…) with a test
  signature. What cannot be checked offline (app record, build number already used, server-side analysis) Apple
  checks on Distribute.
- **Export .ipa…** — a signed `.ipa` in a Windows folder: *App Store Connect* (Apple Distribution signing, to upload
  another way) or *Development* (installs on iPhones registered in your account; certificate and profile are created
  automatically). Ad Hoc and Enterprise are not supported by omarchy-apple-dev.
- **⬆ Distribute: TestFlight** — build, sign with your certificate and upload; after Apple's processing (5–30 min)
  the build appears in TestFlight.
- **⬆ Distribute: App Store** — the same, then wait for processing (up to an hour; you may close the window), create
  the version, attach the build and fill in “What's New”. Submitting for review stays a manual step on the website.
- **App log** — the app's output from the iPhone in real time, until **Stop**.
- **Crash reports** — pull this app's crash reports from the iPhone and symbolicate them (also saved to `crash-…`).

### App Store Connect tab
Create a Team API key once (App Store Connect → Users and Access → Integrations → Team Keys, App Manager role),
download the `.p8` and press **Choose .p8…** — it is copied to `~/.appstoreconnect/private_keys` in WSL (mode 600).
**Test key** lists your apps and checks the record for the selected project.
- **Builds** — uploaded builds of the selected project with Apple processing and TestFlight status.
- **Prepare for review…** — pick an uploaded, processed build; create the version, attach it, fill in “What's New”.

### Maintenance tab (each action asks first)
- **Update all…** — `git pull` omarchy-apple-dev and rerun `install-toolchain.sh` (new Swift, xtool, SDK, ipsw).
  Shows what will happen first, including the omarchy-apple-dev commit this app version was checked with; can take
  hours on a slow connection. A patched `usbmuxd-wsl` package is kept. With local changes in the repository
  `git pull` is skipped (stash them first: `git stash`, update, `git stash pop`).
- **Roll back omarchy-apple-dev** — return the checkout to the commit this app version was checked with, when a
  build or upload broke after an update. `git reset --hard` on the branch (refused with local changes); Swift,
  xtool and the SDK stay as installed; **Update all…** brings the scripts forward again later.
- **Repair (--repair)** — restore the SDK registration and Swift patches (e.g. after a `swift-bin` upgrade).
- **Set up Flutter…** — build the Dart iOS compiler for the installed Flutter (`flutter/setup.sh`, ~7 GB).
- **Set up Simulator…** — optional: install [x86Sim](https://github.com/x86sim/x86sim) in WSL, let it download iOS 27.2
  from Apple (~8 GB) and create an iPhone. Needs 45 GB free on the Windows drive that holds WSL. Apple's license allows
  its simulators only on Apple-branded computers; the dialog says so before anything is downloaded. It also builds
  x86Sim's Mesa driver, so the GPU draws, and with an NVIDIA card downloads FFmpeg, so it encodes the picture for the
  browser; without them the simulator works, less smoothly. A discrete card needs Resizable BAR on in the BIOS.
  Run it again after an update of this app: what is already there is kept.
- **Task history** — the last 40 tasks with result and duration; click one for the end of its log, double-click
  (or **Open log**) for all of it. Also **History…** above the log.
- **omarchy-apple-dev history**, **App history**, **Project page**.

### Log
- **Find…** or **Ctrl+F** — search the log: every match is highlighted; Enter / Shift+Enter (or F3) go to the
  next / previous, Esc closes.
- **Errors only** — hide everything except error lines and the task headers they belong to.
- **Save…** writes the log to a file, **Clear** empties it, **Stop** stops the running task.

### Settings tab
WSL distro, user, omarchy-apple-dev folder (**Browse…** if you moved it) and projects folder.
**Check for new versions of this app once a day** (on by default). The request is anonymous (only the app's name and
version); **Check now** asks at once.

### Bottom bar and updates
The bottom of the window shows the app's version. When GitHub has a newer release, “Version X is available — what's
new” (the release page) and **⬆ Update to X** appear there. **Update**:
- next to a git checkout of this repository: `git pull`, then restart;
- a plain exe: downloads the new `OmarchyAppleDevGUI.exe` from the release, checks its SHA-256 against the release's
  `.sha256` file (nothing is replaced on a mismatch), swaps the exe (the previous one is kept as `.exe.old` until
  the next start) and restarts.

## Where things are

| What | Where |
|---|---|
| Settings | `%APPDATA%\OmarchyAppleDevGUI\config.json` |
| Task logs | `~/.local/share/omarchy-gui/jobs/` in WSL (last 40) |
| API key | `~/.appstoreconnect/private_keys/` in WSL |
| Build output | Swift: `<project>/xtool/`; Flutter: `<project>/build/ios-linux/` |

## Limitations

- Everything omarchy-apple-dev cannot do, this app cannot do either: Flutter builds for the iPhone are release
  mode only (no hot reload on the phone), no Ad Hoc or Enterprise signing.
- The app never submits for App Review.
- Flutter projects without plugins need a small workaround (the app adds an empty plugin list through a wrapper,
  `~/flutter/bin/omarchy-flutter`, hidden from Flutter's git).

## Building from source

```powershell
git clone https://github.com/bakhadev/omarchy-apple-dev-gui.git
cd omarchy-apple-dev-gui
powershell -ExecutionPolicy Bypass -File build.ps1   # needs Python 3.11+ for Windows
```

`build.ps1` runs the tests first and builds nothing if one fails (`-SkipTests` to build anyway).

`OmarchyAppleDevGUI.exe` is a small launcher with the interface (`app.py` and the `ogui/` package) bundled. If an
`app.py` sits next to the exe, it and the `ogui/` folder beside it are used instead — so you can edit or `git pull`
the interface and just restart, without rebuilding.

The icon is `assets/icon.ico`; `tools/make_icon.py` draws it (needs Pillow, only for that script).

Code layout: `app.py` is the entry point (window, tabs, plumbing); `ogui/` holds the rest — `config.py` (constants,
settings file), `helpers.py`, `icons.py` (PNG alpha removal), `scripts.py` (bash/Python run inside WSL), and one
module per area: `jobs.py`, `status.py`, `maintenance.py`, `projects.py`, `new_project.py`, `distribute.py`,
`simulator.py`, `appstore.py`, `updates.py`, `history.py`, `logview.py`, `shortcuts.py`. Each area is a mixin class that `App` inherits.

Tests: `python -m pip install pytest`, then `python -m pytest` from the repository root (`tests/`), before a
release build. They cover the logic that needs no window or WSL; some of them need a Linux bash and are skipped on Windows:
run `python3 -m pytest` in WSL (from `/mnt/c/...`) to cover those too.

## Versioning

[Semantic Versioning](https://semver.org): `APP_VERSION` in `ogui/config.py`, a section in [CHANGELOG.md](CHANGELOG.md),
and a git tag `vX.Y.Z`. The window title shows the version (and `git describe` when run from a checkout).

## License

[MIT](LICENSE). omarchy-apple-dev is a separate project by Joshua Warren, also under the MIT License.
